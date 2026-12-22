"""Provision and verify the shared daily GPU before video jobs are enabled."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.gpu.comfyui_client import ComfyUIClient, comfyui_base_url
from app.gpu.daily_session_manager import DailyGpuSessionManager
from app.gpu.provisioning_store import InstanceProvisioningStore
from app.gpu.vast_client import VastClient
from app.gpu.schemas import GpuOffer
from app.gpu.remote_model_bootstrap import download_ltx_models_over_ssh


REQUIRED_MODELS = (
    "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",
    "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
    "ltx-2.5-video-vae-conv-bf16.safetensors",
)


async def provision_and_verify(*, session_id: str, offer_id: int, settings: Settings,
                               client: VastClient, daily: DailyGpuSessionManager) -> dict[str, Any]:
    store = InstanceProvisioningStore(settings.gpu_session_database_path, 960)
    requested_at = datetime.fromisoformat(store.get(session_id)['started_at'])
    elapsed_before_worker = max(0.0, (datetime.now(timezone.utc) - requested_at).total_seconds())
    started = time.monotonic()
    creation_deadline = started + max(0.0, 360.0 - elapsed_before_worker)
    model_deadline = creation_deadline + settings.gpu_model_download_timeout_seconds
    if creation_deadline <= started:
        store.update(session_id, status='failed', stage='failed', progress=100, error='Six-minute provisioning deadline expired in the queue.')
        return store.get(session_id)
    instance_id: int | None = None
    offer = None
    try:
        store.update(session_id, status="running", stage="validating_offer", progress=5)
        saved_offer = store.get(session_id).get("details", {}).get("selected_offer")
        if not saved_offer or int(saved_offer.get("offer_id", 0)) != int(offer_id):
            raise RuntimeError("Selected GPU offer snapshot is missing or does not match this provisioning request.")
        # The offer was discovered and saved during the user selection window.
        # Avoid a second broad /bundles search; PUT /asks/{offer_id} is the
        # authoritative availability check when creating the rental.
        offer = GpuOffer.model_validate(saved_offer)
        if (offer.inet_down_mbps or 0) < 600 or (offer.inet_up_mbps or 0) < 600:
            raise RuntimeError(
                f"Offer network does not meet 600 Mbps minimum (down={offer.inet_down_mbps}, up={offer.inet_up_mbps})."
            )
        store.update(session_id, stage="creating_instance", progress=12,
                     details={"offer_download_mbps": offer.inet_down_mbps,
                              "offer_upload_mbps": offer.inet_up_mbps,
                              "network_check": "advertised_offer_metrics_passed"})
        instance_id = await asyncio.wait_for(daily.acquire(
            offer_id=offer_id, hourly_rate_usd=offer.dph_total,
            disk_gb=settings.gpu_disk_gb, template_hash=settings.gpu_template_hash,
            image=settings.gpu_image, port=settings.comfyui_port,
            batch_id=f"provision_{session_id[:20]}",
        ), timeout=max(1.0, creation_deadline - time.monotonic()))
        store.update(session_id, stage="waiting_for_instance", progress=30,
                     instance_id=instance_id)
        state: dict[str, Any] = {}
        while time.monotonic() < creation_deadline:
            state = await client.get_instance(instance_id)
            actual = state.get("actual_status") or state.get("status") or state.get("cur_state") or "unknown"
            store.update(session_id, stage="waiting_for_instance", progress=35,
                         details={"provider_status": str(actual)})
            if str(actual).lower() in {"running", "ready"}:
                try:
                    comfyui_base_url(state, settings.comfyui_port)
                    break
                except Exception:
                    pass
            await asyncio.sleep(5)
        else:
            raise TimeoutError("GPU instance did not reach running state within 6 minutes.")
        if time.monotonic() >= creation_deadline:
            raise TimeoutError("Six-minute provisioning deadline exceeded.")
        # Reject an instance whose provider-reported network metrics fall below
        # the offer threshold. These are provider metrics, not a synthetic speed test.
        down = state.get("inet_down") or state.get("inet_down_mbps")
        up = state.get("inet_up") or state.get("inet_up_mbps")
        if down is not None and float(down) < 600 or up is not None and float(up) < 600:
            raise RuntimeError(f"Instance network metrics below 600 Mbps (down={down}, up={up}).")
        store.update(session_id, stage="downloading_ltx_models", progress=45,
                     details={"instance_download_mbps": down, "instance_upload_mbps": up,
                              "model_download_timeout_seconds": settings.gpu_model_download_timeout_seconds})
        async def report_model(event: dict[str, Any], completed: int, total: int) -> None:
            store.update(session_id, stage="downloading_ltx_models",
                         progress=45 + int(35 * completed / max(total, 1)),
                         details={"last_model_event": event, "models_completed": completed,
                                  "models_total": total})
        state_for_ssh = dict(state)
        state_for_ssh["ssh_host"] = state.get("ssh_host") or state.get("public_ipaddr") or state.get("ip")
        if not state_for_ssh.get("ssh_port"):
            ssh_entries = (state.get("ports") or {}).get("22/tcp") or []
            if isinstance(ssh_entries, dict):
                ssh_entries = [ssh_entries]
            if ssh_entries:
                state_for_ssh["ssh_port"] = ssh_entries[0].get("HostPort") or ssh_entries[0].get("host_port")
        model_deadline = time.monotonic() + settings.gpu_model_download_timeout_seconds
        download_result = await download_ltx_models_over_ssh(
            instance=state_for_ssh,
            private_key_path=settings.gpu_ssh_private_key_path,
            username=settings.gpu_ssh_username,
            comfyui_dir=settings.gpu_comfyui_directory,
            hf_token=settings.hf_token.get_secret_value(),
            timeout_seconds=settings.gpu_model_download_timeout_seconds,
            progress_callback=report_model,
        )
        store.update(session_id, stage="starting_comfyui", progress=84,
                     details={"model_download": download_result})
        base_url = comfyui_base_url(state, settings.comfyui_port)
        comfy = ComfyUIClient(base_url, timeout_seconds=10)
        remaining = max(1, model_deadline - time.monotonic())
        await comfy.wait_until_ready(timeout_seconds=remaining, poll_seconds=3)
        store.update(session_id, stage="checking_ltx_models", progress=94)
        async with comfy._client() as http:
            response = await http.get(f"{comfy.base_url}/object_info")
            response.raise_for_status()
            info = response.json()
        serialized = str(info)
        missing = [name for name in REQUIRED_MODELS if name not in serialized]
        if missing:
            raise RuntimeError("LTX-2.5 files downloaded but ComfyUI does not expose these model choices: " + ", ".join(missing))
        if time.monotonic() > model_deadline:
            raise TimeoutError("LTX-2.5 model download/readiness exceeded its ten-minute deadline.")
        store.update(session_id, status="ready", stage="ready", progress=100,
                     details={"comfyui": "ready", "ltx_models": "verified_in_comfyui_object_info",
                              "elapsed_seconds": round(time.monotonic() - started, 1),
                              "readiness_note": "Model files must be preloaded in the template; this check verifies ComfyUI's model choices."})
        daily.release_batch(instance_id)
        return store.get(session_id)
    except Exception as exc:
        if instance_id is not None:
            # Release the provisioning hold. Daily cleanup then applies the normal
            # safe idle grace. Do not destroy an instance still referenced by work.
            daily.release_batch(instance_id)
        store.update(session_id, status="failed", stage="failed", progress=100,
                     error=str(exc), instance_id=instance_id)
        return store.get(session_id)
