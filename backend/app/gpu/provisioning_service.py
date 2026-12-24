"""Rent the selected Vast GPU, install ComfyUI/LTX-2.5, and verify readiness."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from app.config import Settings
from app.gpu.comfyui_client import ComfyUIClient, comfyui_base_url
from app.gpu.provisioning_store import InstanceProvisioningStore
from app.gpu.vast_client import VastClient
from app.gpu.schemas import GpuOffer
from app.gpu.remote_model_bootstrap import download_ltx_models_over_ssh


REQUIRED_MODELS = (
    "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",
    "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
    "ltx-2.5-video-vae-conv-bf16.safetensors",
)


async def provision_and_verify(
    *,
    session_id: str,
    offer_id: int,
    settings: Settings,
    client: VastClient,
) -> dict[str, Any]:
    store = InstanceProvisioningStore(
        settings.gpu_session_database_path, timeout_seconds=7200
    )
    started = time.monotonic()
    instance_id: int | None = None
    try:
        store.update(session_id, status="running", stage="validating_offer", progress=5)
        saved_offer = store.get(session_id).get("details", {}).get("selected_offer")
        if not saved_offer or int(saved_offer.get("offer_id", 0)) != int(offer_id):
            raise RuntimeError("Selected GPU offer snapshot is missing or does not match this request.")
        offer = GpuOffer.model_validate(saved_offer)

        store.update(session_id, stage="renting_gpu", progress=10)
        instance_id = await client.create_instance(
            offer_id,
            disk_gb=max(settings.gpu_disk_gb, 150),
            template_hash=settings.gpu_template_hash,
            image=settings.gpu_image,
            port=settings.comfyui_port,
            label=f"vidstudio-ltx-{session_id[:12]}",
        )
        store.update(
            session_id,
            stage="waiting_for_gpu",
            progress=20,
            instance_id=instance_id,
            details={"selected_gpu": offer.model_dump()},
        )

        deadline = time.monotonic() + 600
        state: dict[str, Any] = {}
        while time.monotonic() < deadline:
            state = await client.get_instance(instance_id)
            actual = (
                state.get("actual_status")
                or state.get("status")
                or state.get("cur_state")
                or "unknown"
            )
            store.update(
                session_id,
                stage="waiting_for_gpu",
                progress=25,
                details={"provider_status": str(actual)},
            )
            if str(actual).lower() in {"running", "ready"}:
                break
            await asyncio.sleep(5)
        else:
            raise TimeoutError("Vast.ai GPU did not reach running state within 10 minutes.")

        store.update(session_id, stage="installing_comfyui_and_ltx", progress=30)

        async def report_model(event: dict[str, Any], completed: int, total: int) -> None:
            setup_event = event.get("event")
            if setup_event in {"installing_comfyui", "installing_comfyui_dependencies"}:
                stage, progress = "installing_comfyui", 35
            elif setup_event == "comfyui_dependencies_ready":
                stage, progress = "comfyui_dependencies_ready", 42
            else:
                stage, progress = "downloading_ltx_models", 45 + int(
                    35 * completed / max(total, 1)
                )
            store.update(
                session_id,
                stage=stage,
                progress=progress,
                details={
                    "last_setup_event": event,
                    "models_completed": completed,
                    "models_total": total,
                },
            )

        state_for_ssh = dict(state)
        state_for_ssh["ssh_host"] = (
            state.get("ssh_host") or state.get("public_ipaddr") or state.get("ip")
        )
        if not state_for_ssh.get("ssh_port"):
            ssh_entries = (state.get("ports") or {}).get("22/tcp") or []
            if isinstance(ssh_entries, dict):
                ssh_entries = [ssh_entries]
            if ssh_entries:
                state_for_ssh["ssh_port"] = (
                    ssh_entries[0].get("HostPort")
                    or ssh_entries[0].get("host_port")
                )

        await download_ltx_models_over_ssh(
            instance=state_for_ssh,
            private_key_path=settings.gpu_ssh_private_key_path,
            username=settings.gpu_ssh_username,
            comfyui_dir=settings.gpu_comfyui_directory,
            hf_token=settings.hf_token.get_secret_value(),
            timeout_seconds=settings.gpu_model_download_timeout_seconds,
            progress_callback=report_model,
        )

        store.update(session_id, stage="checking_comfyui", progress=86)
        # Refresh provider state because public port mappings can appear after boot.
        state = await client.get_instance(instance_id)
        base_url = comfyui_base_url(state, settings.comfyui_port)
        comfy = ComfyUIClient(
            base_url, timeout_seconds=settings.comfyui_http_timeout_seconds
        )
        await comfy.wait_until_ready(
            timeout_seconds=settings.comfyui_startup_timeout_seconds,
            poll_seconds=settings.comfyui_poll_seconds,
        )

        store.update(session_id, stage="verifying_ltx_models", progress=95)
        async with comfy._client() as http:
            response = await http.get(f"{comfy.base_url}/object_info")
            response.raise_for_status()
            info = response.json()
        serialized = str(info)
        missing = [name for name in REQUIRED_MODELS if name not in serialized]
        if missing:
            raise RuntimeError(
                "ComfyUI started, but these LTX-2.5 model choices are missing: "
                + ", ".join(missing)
            )

        return store.update(
            session_id,
            status="ready",
            stage="ready",
            progress=100,
            instance_id=instance_id,
            details={
                "comfyui": "ready",
                "ltx_models": "all three required model files verified",
                "elapsed_seconds": round(time.monotonic() - started, 1),
            },
        )
    except Exception as exc:
        cleanup_error = None
        if instance_id is not None:
            try:
                await client.destroy_instance(instance_id)
            except Exception as destroy_exc:
                cleanup_error = str(destroy_exc)
        message = str(exc)
        if cleanup_error:
            message += f" | GPU cleanup also failed: {cleanup_error}"
        return store.update(
            session_id,
            status="failed",
            stage="failed",
            progress=100,
            error=message,
            instance_id=instance_id,
        )
