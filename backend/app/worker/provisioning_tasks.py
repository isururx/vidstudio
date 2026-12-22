"""Celery entry point for pre-generation GPU provisioning."""
import asyncio

from app.config import get_settings
from app.gpu.production_orchestrator import build_orchestrator
from app.gpu.provisioning_service import provision_and_verify
from app.gpu.provisioning_store import InstanceProvisioningStore
from app.worker.celery_app import celery_app


@celery_app.task(name="vidstudio.provision_gpu_instance")
def provision_gpu_instance(session_id: str, offer_id: int):
    settings = get_settings()
    orchestrator = build_orchestrator(settings)
    return asyncio.run(provision_and_verify(
        session_id=session_id, offer_id=offer_id, settings=settings,
        client=orchestrator.vast_client, daily=orchestrator.daily_session_manager,
    ))
