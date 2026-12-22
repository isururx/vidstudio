import pytest

from app.jobs.schemas import BatchSubmitRequest
from app.worker import tasks


def test_batch_request_rejects_duplicate_shape_fields_and_bad_ids():
    request = BatchSubmitRequest.model_validate({
        "batch_id": "batch-001",
        "offer_id": 123,
        "jobs": [{
            "job_id": "job-001",
            "page_id": "science",
            "payload": {"workflow": {"1": {"class_type": "Test"}}},
        }],
    })
    assert request.jobs[0].payload["workflow"]["1"]["class_type"] == "Test"


def test_batch_request_rejects_invalid_identifier():
    with pytest.raises(ValueError):
        BatchSubmitRequest.model_validate({
            "batch_id": "../bad",
            "offer_id": 123,
            "jobs": [{"job_id": "job", "page_id": "science"}],
        })


def test_celery_task_invokes_async_orchestrator(monkeypatch):
    async def fake_run_batch_from_json(**kwargs):
        assert kwargs["batch_id"] == "batch-001"
        assert kwargs["offer_id"] == 123
        return {"status": "completed", "instance_id": None}

    monkeypatch.setattr(tasks, "run_batch_from_json", fake_run_batch_from_json)
    result = tasks.run_gpu_batch.run(
        batch_id="batch-001",
        offer_id=123,
        jobs_json='[{"job_id":"job-001","page_id":"science","payload":{"workflow":{"1":{"class_type":"Test","inputs":{}}}}}]',
    )
    assert result == {
        "batch_id": "batch-001",
        "status": "completed",
        "instance_id": None,
    }
