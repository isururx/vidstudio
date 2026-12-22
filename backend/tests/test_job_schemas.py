import pytest
from pydantic import ValidationError

from app.jobs.schemas import BatchSubmitRequest


def valid_request():
    return {
        "batch_id": "batch_test_001",
        "offer_id": 123,
        "jobs": [{
            "job_id": "video_test_001",
            "page_id": "vidstudio",
            "payload": {"workflow": {"1": {"class_type": "SaveVideo", "inputs": {}}}},
        }],
    }


def test_batch_request_accepts_comfyui_api_workflow():
    request = BatchSubmitRequest.model_validate(valid_request())
    assert request.jobs[0].payload["workflow"]["1"]["class_type"] == "SaveVideo"


@pytest.mark.parametrize("payload", [{}, {"workflow": {}}, {"workflow": []}, {"workflow": "not-json-object"}])
def test_batch_request_rejects_missing_or_invalid_workflow(payload):
    data = valid_request()
    data["jobs"][0]["payload"] = payload
    with pytest.raises(ValidationError):
        BatchSubmitRequest.model_validate(data)


def test_batch_request_rejects_duplicate_job_ids():
    data = valid_request()
    data["jobs"].append({**data["jobs"][0], "page_id": "another_page"})
    with pytest.raises(ValidationError):
        BatchSubmitRequest.model_validate(data)
