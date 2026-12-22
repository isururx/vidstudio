"""Composition layer connecting Vast.ai, ComfyUI, media download and verified R2."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import Settings
from app.gpu.comfyui_client import ComfyUIClient, comfyui_base_url
from app.gpu.media_output import execute_workflow_and_download, upload_media_to_r2
from app.gpu.cost_ledger import GpuCostLedger
from app.gpu.daily_session_manager import DailyGpuSessionManager
from app.gpu.session_manager import BatchJob, GpuSessionManager
from app.gpu.vast_client import VastClient


class ProductionOrchestratorError(RuntimeError):
    pass


def _safe_segment(value: str, label: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise ProductionOrchestratorError(f"Invalid {label}.")
    return value


class GpuProductionOrchestrator:
    """Run a whole batch on one GPU; preserve the instance on any unsafe failure."""

    def __init__(
        self,
        *,
        settings: Settings,
        vast_client: VastClient,
        session_manager: GpuSessionManager,
        daily_session_manager: DailyGpuSessionManager | None = None,
        output_root: str | Path = "data/gpu_outputs",
    ) -> None:
        self.settings = settings
        self.vast_client = vast_client
        self.session_manager = session_manager
        self.daily_session_manager = daily_session_manager
        self.output_root = Path(output_root)

    async def run_batch(
        self, *, batch_id: str, offer_id: int, jobs: list[BatchJob],
        lease_owner: str | None = None,
    ) -> dict[str, Any]:
        cfg = self.settings
        if not all((
            cfg.r2_account_id, cfg.r2_access_key_id.get_secret_value(),
            cfg.r2_secret_access_key.get_secret_value(), cfg.r2_bucket,
        )):
            raise ProductionOrchestratorError("Cloudflare R2 credentials/bucket are not configured.")
        if not cfg.gpu_template_hash and not cfg.gpu_image:
            raise ProductionOrchestratorError("Configure GPU_TEMPLATE_HASH or GPU_IMAGE.")
        if cfg.gpu_hourly_rate_cap_usd <= 0:
            raise ProductionOrchestratorError("GPU hourly rate cap must be greater than zero.")
        # A persisted batch must resume against its original instance. Requiring
        # its old offer to remain listed would incorrectly block safe recovery.
        existing_batch = self.session_manager.get_batch(batch_id)
        selected_offer = None
        if existing_batch is None:
            offers = await self.vast_client.search_offers(limit=500)
            selected_offer = next((offer for offer in offers if offer.offer_id == offer_id), None)
            if selected_offer is None:
                raise ProductionOrchestratorError(
                    f"Vast.ai offer {offer_id} is not currently listed as verified and rentable."
                )
            if selected_offer.dph_total > cfg.gpu_hourly_rate_cap_usd:
                raise ProductionOrchestratorError(
                    f"Offer {offer_id} exceeds the configured GPU hourly rate cap."
                )
            if selected_offer.gpu_vram_gb < cfg.min_production_vram_gb:
                raise ProductionOrchestratorError("Selected GPU does not meet minimum VRAM requirements.")
            if selected_offer.system_ram_gb < cfg.min_system_ram_gb:
                raise ProductionOrchestratorError("Selected host does not meet minimum system RAM requirements.")
            if selected_offer.disk_gb < cfg.gpu_disk_gb:
                raise ProductionOrchestratorError("Selected offer does not meet the configured disk requirement.")

        instance_cache: dict[str, Any] = {}
        output_dir = self.output_root / batch_id

        async def ensure_comfy(instance_id: int) -> ComfyUIClient:
            if "client" not in instance_cache:
                instance = await self.vast_client.get_instance(instance_id)
                base_url = comfyui_base_url(instance, cfg.comfyui_port)
                client = ComfyUIClient(
                    base_url, timeout_seconds=cfg.comfyui_http_timeout_seconds
                )
                await client.wait_until_ready(
                    timeout_seconds=cfg.comfyui_startup_timeout_seconds,
                    poll_seconds=cfg.comfyui_poll_seconds,
                )
                instance_cache["client"] = client
            return instance_cache["client"]

        async def runner(instance_id: int, job: BatchJob) -> list[Path]:
            workflow = job.payload.get("workflow")
            if not isinstance(workflow, dict) or not workflow:
                raise ProductionOrchestratorError(
                    f"Job {job.job_id} is missing a non-empty API-format workflow."
                )
            client = await ensure_comfy(instance_id)
            job_dir = output_dir / _safe_segment(job.job_id, "job_id")
            return await execute_workflow_and_download(
                comfyui_client=client,
                workflow=workflow,
                output_dir=job_dir,
                download_max_bytes=cfg.comfyui_download_max_bytes,
            )

        async def uploader(job: BatchJob, path: Path) -> dict[str, Any]:
            return await upload_media_to_r2(
                file_path=path,
                page_id=_safe_segment(job.page_id, "page_id"),
                job_id=_safe_segment(job.job_id, "job_id"),
                account_id=cfg.r2_account_id,
                access_key_id=cfg.r2_access_key_id.get_secret_value(),
                secret_access_key=cfg.r2_secret_access_key.get_secret_value(),
                bucket=cfg.r2_bucket,
            )

        # New batches acquire the shared daily instance; retries remain pinned to
        # their original persisted instance through the batch recovery path.
        shared_instance_id = None
        acquired_daily = False
        if existing_batch is None and self.daily_session_manager is not None:
            shared_instance_id = await self.daily_session_manager.acquire(
                offer_id=offer_id,
                hourly_rate_usd=selected_offer.dph_total,
                disk_gb=cfg.gpu_disk_gb,
                template_hash=cfg.gpu_template_hash,
                image=cfg.gpu_image,
                port=cfg.comfyui_port,
                batch_id=batch_id,
            )
            acquired_daily = True
        elif existing_batch is not None and self.daily_session_manager is not None:
            candidate_id = existing_batch.get("instance_id")
            if candidate_id and await self.daily_session_manager.attach_existing(int(candidate_id)):
                shared_instance_id = int(candidate_id)
                acquired_daily = True
        try:
            return await self.session_manager.run_batch(
                batch_id=batch_id,
                offer_id=offer_id,
                jobs=jobs,
                disk_gb=cfg.gpu_disk_gb,
                template_hash=cfg.gpu_template_hash,
                image=cfg.gpu_image,
                port=cfg.comfyui_port,
                runner=runner,
                verified_uploader=uploader,
                lease_owner=lease_owner,
                existing_instance_id=shared_instance_id,
                keep_instance_alive=acquired_daily,
            )
        finally:
            if acquired_daily and shared_instance_id is not None:
                self.daily_session_manager.release_batch(shared_instance_id)


def build_orchestrator(settings: Settings | None = None) -> GpuProductionOrchestrator:
    """Build the production composition root without renting a GPU."""
    from app.config import get_settings

    cfg = settings or get_settings()
    api_key = cfg.vast_api_key.get_secret_value()
    client = VastClient(api_key, base_url=cfg.vast_api_base_url)
    manager = GpuSessionManager(
        client=client, database_path=cfg.gpu_session_database_path
    )
    ledger = GpuCostLedger(cfg.gpu_session_database_path, cfg.max_monthly_gpu_budget_usd)
    daily = DailyGpuSessionManager(
        client=client, database_path=cfg.gpu_session_database_path, ledger=ledger,
        idle_timeout_seconds=cfg.gpu_idle_timeout_seconds,
        timezone_name=cfg.gpu_session_timezone,
        cutoff_time=cfg.gpu_daily_cutoff_time,
    )
    return GpuProductionOrchestrator(
        settings=cfg, vast_client=client, session_manager=manager,
        daily_session_manager=daily,
    )


async def run_batch_from_json(
    *, batch_id: str, offer_id: int, jobs_json: str,
    settings: Settings | None = None, lease_owner: str | None = None,
) -> dict[str, Any]:
    """Convenience entry point for a future queue worker; accepts JSON job payloads."""
    try:
        raw_jobs = json.loads(jobs_json)
    except json.JSONDecodeError as exc:
        raise ValueError("jobs_json must be valid JSON.") from exc
    if not isinstance(raw_jobs, list):
        raise ValueError("jobs_json must contain a list.")
    jobs = [
        BatchJob(
            job_id=str(item["job_id"]),
            page_id=str(item["page_id"]),
            payload=item.get("payload") or {},
        )
        for item in raw_jobs
    ]
    return await build_orchestrator(settings).run_batch(
        batch_id=batch_id, offer_id=offer_id, jobs=jobs, lease_owner=lease_owner
    )
