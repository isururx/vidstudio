"""Synchronous Celery entry points for async GPU orchestration."""
import asyncio

from app.gpu.production_orchestrator import run_batch_from_json
from app.worker.celery_app import celery_app


@celery_app.task(name="vidstudio.run_gpu_batch", bind=True, max_retries=0)
def run_gpu_batch(self, batch_id: str, offer_id: int, jobs_json: str):
    # No automatic retry: the current session manager cannot resume a persisted
    # instance safely. A failed/crashed task must be inspected before requeueing.
    result = asyncio.run(
        run_batch_from_json(
            batch_id=batch_id,
            offer_id=offer_id,
            jobs_json=jobs_json,
        )
    )
    return {
        "batch_id": batch_id,
        "status": result.get("status", "unknown"),
        "instance_id": result.get("instance_id"),
    }
