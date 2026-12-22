"""Request and response schemas for queued production batches."""
from typing import Any

from pydantic import BaseModel, Field, model_validator


class BatchJobRequest(BaseModel):
    job_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    page_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    payload: dict[str, Any] = Field(min_length=1)

    @model_validator(mode="after")
    def require_comfyui_workflow(self):
        workflow = self.payload.get("workflow")
        if not isinstance(workflow, dict) or not workflow:
            raise ValueError("Each job payload must contain a non-empty ComfyUI API-format 'workflow' object.")
        return self


class BatchSubmitRequest(BaseModel):
    batch_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    offer_id: int = Field(gt=0)
    jobs: list[BatchJobRequest] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_job_ids(self):
        ids = [job.job_id for job in self.jobs]
        if len(ids) != len(set(ids)):
            raise ValueError("job_id values must be unique within a batch.")
        return self


class BatchSubmitResponse(BaseModel):
    batch_id: str
    task_id: str
    status: str
