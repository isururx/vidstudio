"""Synchronous Celery entry points for async GPU orchestration."""
import asyncio
import os
import uuid

from app.gpu.production_orchestrator import run_batch_from_json
from app.worker.celery_app import celery_app


@celery_app.task(
    name="vidstudio.run_gpu_batch",
    bind=True,
    max_retries=1,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=30,
    retry_jitter=True,
)
def run_gpu_batch(self, batch_id: str, offer_id: int, jobs_json: str):
    # A single retry is safe only because the session manager resumes a
    # failed_retryable or lease-expired batch on its original, explicitly running GPU instance.
    # It never provisions a replacement for an existing batch ID.
    result = asyncio.run(
        run_batch_from_json(
            batch_id=batch_id,
            offer_id=offer_id,
            jobs_json=jobs_json,
            lease_owner=f"{self.request.hostname or 'worker'}:{os.getpid()}:{uuid.uuid4().hex}",
        )
    )
    return {
        "batch_id": batch_id,
        "status": result.get("status", "unknown"),
        "instance_id": result.get("instance_id"),
    }


@celery_app.task(name="vidstudio.cleanup_idle_gpu_session")
def cleanup_idle_gpu_session():
    """Stop the daily GPU only after idle grace or the daily cutoff."""
    from app.gpu.production_orchestrator import build_orchestrator

    orchestrator = build_orchestrator()
    if orchestrator.daily_session_manager is None:
        return {"status": "daily_session_manager_unavailable"}
    return asyncio.run(orchestrator.daily_session_manager.cleanup_if_idle())
