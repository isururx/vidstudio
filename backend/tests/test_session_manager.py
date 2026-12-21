from pathlib import Path

import pytest

from app.gpu.session_manager import BatchJob, GpuSessionManager


class FakeVast:
    def __init__(self):
        self.created = []
        self.destroyed = []

    async def create_instance(self, offer_id, **kwargs):
        self.created.append((offer_id, kwargs))
        return 456

    async def destroy_instance(self, instance_id):
        self.destroyed.append(instance_id)


@pytest.mark.asyncio
async def test_batch_reuses_one_gpu_and_destroys_after_all_outputs_verified(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    jobs = [
        BatchJob("job-a", "science", {"prompt": "A"}),
        BatchJob("job-b", "babies", {"prompt": "B"}),
    ]
    seen_instances = []

    async def runner(instance_id, job):
        seen_instances.append(instance_id)
        return [Path(f"{job.job_id}.mp4")]

    async def uploader(job, path):
        return {"key": f"reels/{job.page_id}/{job.job_id}/{path.name}",
                "verified": True, "sha256": "abc"}

    result = await manager.run_batch(
        batch_id="batch-1", offer_id=88, jobs=jobs, disk_gb=150,
        template_hash="template", port=8188, runner=runner,
        verified_uploader=uploader,
    )

    assert seen_instances == [456, 456]
    assert len(client.created) == 1
    assert client.destroyed == [456]
    assert result["status"] == "completed"
    assert all(job["status"] == "uploaded_verified" for job in result["jobs"])


@pytest.mark.asyncio
async def test_upload_failure_keeps_gpu_alive_and_persists_instance(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job = BatchJob("job-a", "science", {})

    async def runner(instance_id, job):
        return [Path("result.mp4")]

    async def uploader(job, path):
        return {"verified": False}

    with pytest.raises(RuntimeError, match="not verified"):
        await manager.run_batch(
            batch_id="batch-fail", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=runner,
            verified_uploader=uploader,
        )

    state = manager.get_batch("batch-fail")
    assert state["status"] == "failed_retryable"
    assert state["instance_id"] == 456
    assert client.destroyed == []


@pytest.mark.asyncio
async def test_empty_generation_does_not_destroy_gpu(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job = BatchJob("job-a", "science", {})

    async def runner(instance_id, job):
        return []

    async def uploader(job, path):
        return {"verified": True}

    with pytest.raises(RuntimeError, match="no output"):
        await manager.run_batch(
            batch_id="batch-empty", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=runner,
            verified_uploader=uploader,
        )

    assert client.destroyed == []
    assert manager.get_batch("batch-empty")["instance_id"] == 456


@pytest.mark.asyncio
async def test_duplicate_job_ids_are_rejected_before_rental(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job = BatchJob("same", "science", {})

    async def unused_runner(instance_id, job):
        return []

    async def unused_uploader(job, path):
        return {"verified": True}

    with pytest.raises(ValueError, match="unique"):
        await manager.run_batch(
            batch_id="batch-duplicate", offer_id=88, jobs=[job, job], disk_gb=150,
            template_hash="template", port=8188, runner=unused_runner,
            verified_uploader=unused_uploader,
        )
    assert client.created == []
