"""Request and response schemas for queued production batches."""
from typing import Any

from pydantic import BaseModel, Field


class BatchJobRequest(BaseModel):
    job_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    page_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    payload: dict[str, Any] = Field(default_factory=dict)


class BatchSubmitRequest(BaseModel):
    batch_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    offer_id: int = Field(gt=0)
    jobs: list[BatchJobRequest] = Field(min_length=1, max_length=100)


class BatchSubmitResponse(BaseModel):
    batch_id: str
    task_id: str
    status: str
