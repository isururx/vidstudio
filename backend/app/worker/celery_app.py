"""Celery application for asynchronous GPU batch jobs."""
from celery import Celery

from app.config import get_settings

settings = get_settings()
celery_app = Celery(
    "vidstudio",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.worker.tasks", "app.worker.provisioning_tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_time_limit=60 * 60 * 6,
    task_soft_time_limit=60 * 60 * 5 + 50 * 60,
    beat_schedule={
        "cleanup-idle-daily-gpu-every-30-seconds": {
            "task": "vidstudio.cleanup_idle_gpu_session",
            "schedule": 30.0,
        },
    },
)
