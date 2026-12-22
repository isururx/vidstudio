from pathlib import Path

import pytest

from app.gpu.session_manager import BatchJob, GpuSessionManager, SessionLifecycleError


class FakeVast:
    def __init__(self, status="running"):
        self.created = []
        self.destroyed = []
        self.status = status
        self.instance_lookups = []

    async def create_instance(self, offer_id, **kwargs):
        self.created.append((offer_id, kwargs))
        return 456

    async def get_instance(self, instance_id):
        self.instance_lookups.append(instance_id)
        return {"actual_status": self.status}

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


@pytest.mark.asyncio
async def test_resume_reuses_original_gpu_and_skips_verified_jobs(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job_a = BatchJob("job-a", "science", {"prompt": "A"})
    job_b = BatchJob("job-b", "babies", {"prompt": "B"})
    calls = []

    async def runner(instance_id, job):
        calls.append((instance_id, job.job_id))
        return [Path(f"{job.job_id}.mp4")]

    async def failing_uploader(job, path):
        if job.job_id == "job-b":
            return {"verified": False}
        return {"verified": True, "key": f"{job.job_id}.mp4"}

    with pytest.raises(SessionLifecycleError, match="not verified"):
        await manager.run_batch(
            batch_id="batch-resume", offer_id=88, jobs=[job_a, job_b], disk_gb=150,
            template_hash="template", port=8188, runner=runner,
            verified_uploader=failing_uploader,
        )

    async def good_uploader(job, path):
        return {"verified": True, "key": f"{job.job_id}.mp4"}

    result = await manager.run_batch(
        batch_id="batch-resume", offer_id=88, jobs=[job_a, job_b], disk_gb=150,
        template_hash="template", port=8188, runner=runner,
        verified_uploader=good_uploader,
    )

    assert len(client.created) == 1
    assert client.instance_lookups == [456]
    assert calls == [(456, "job-a"), (456, "job-b"), (456, "job-b")]
    assert client.destroyed == [456]
    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_resume_blocks_when_original_gpu_is_not_running(tmp_path):
    client = FakeVast(status="stopped")
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job = BatchJob("job-a", "science", {})

    async def runner(instance_id, job):
        return [Path("result.mp4")]

    async def uploader(job, path):
        return {"verified": False}

    with pytest.raises(SessionLifecycleError, match="not verified"):
        await manager.run_batch(
            batch_id="batch-stopped", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=runner,
            verified_uploader=uploader,
        )

    with pytest.raises(SessionLifecycleError, match="No replacement GPU was rented"):
        await manager.run_batch(
            batch_id="batch-stopped", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=runner,
            verified_uploader=uploader,
        )

    assert len(client.created) == 1
    assert client.destroyed == []
    assert manager.get_batch("batch-stopped")["status"] == "recovery_blocked"


@pytest.mark.asyncio
async def test_expired_running_lease_recovers_original_instance_without_new_rental(tmp_path):
    import sqlite3
    from datetime import datetime, timedelta, timezone

    client = FakeVast()
    db_path = tmp_path / "state.sqlite"
    manager = GpuSessionManager(
        client=client, database_path=db_path, lease_seconds=30, heartbeat_seconds=10
    )
    job = BatchJob("job-lease", "science", {"prompt": "recover"})
    calls = []

    async def runner(instance_id, job):
        calls.append(instance_id)
        return [Path("recovered.mp4")]

    async def uploader(job, path):
        return {"verified": True, "key": "recovered.mp4"}

    async def interrupted_runner(instance_id, job):
        raise RuntimeError("simulated worker interruption")

    with pytest.raises(RuntimeError, match="interruption"):
        await manager.run_batch(
            batch_id="batch-lease", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=interrupted_runner,
            verified_uploader=uploader, lease_owner="worker-old",
        )

    # Model a process crash after a running state was persisted and its lease expired.
    expired = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    with sqlite3.connect(db_path) as db:
        db.execute(
            "UPDATE gpu_batches SET status='running', lease_owner='worker-old', lease_expires_at=? WHERE batch_id=?",
            (expired, "batch-lease"),
        )

    result = await manager.run_batch(
        batch_id="batch-lease", offer_id=88, jobs=[job], disk_gb=150,
        template_hash="template", port=8188, runner=runner,
        verified_uploader=uploader, lease_owner="worker-new",
    )
    assert result["status"] == "completed"
    assert calls == [456]
    assert len(client.created) == 1
    assert client.instance_lookups == [456]
    assert client.destroyed == [456]


@pytest.mark.asyncio
async def test_live_lease_prevents_concurrent_batch_recovery(tmp_path, monkeypatch):
    import asyncio

    client = FakeVast()
    db_path = tmp_path / "state.sqlite"
    manager = GpuSessionManager(
        client=client, database_path=db_path, lease_seconds=30, heartbeat_seconds=10
    )
    job = BatchJob("job-live", "science", {})
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_runner(instance_id, job):
        started.set()
        await release.wait()
        return [Path("live.mp4")]

    async def uploader(job, path):
        return {"verified": True}

    first = asyncio.create_task(manager.run_batch(
        batch_id="batch-live", offer_id=88, jobs=[job], disk_gb=150,
        template_hash="template", port=8188, runner=slow_runner,
        verified_uploader=uploader, lease_owner="worker-one",
    ))
    await started.wait()

    async def refuse_claim(batch_id, owner):
        return False

    monkeypatch.setattr(manager, "_wait_and_claim_lease", refuse_claim)

    async def second_runner(instance_id, job):
        return [Path("duplicate.mp4")]

    with pytest.raises(SessionLifecycleError, match="already owned by a live worker"):
        await manager.run_batch(
            batch_id="batch-live", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=second_runner,
            verified_uploader=uploader, lease_owner="worker-two",
        )

    release.set()
    await first
    assert len(client.created) == 1


@pytest.mark.asyncio
async def test_manual_shutdown_refuses_active_batch(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job = BatchJob("job-active", "science", {})
    import asyncio
    started, release = asyncio.Event(), asyncio.Event()

    async def runner(instance_id, job):
        started.set()
        await release.wait()
        return [Path("active.mp4")]

    async def uploader(job, path):
        return {"verified": True}

    task = asyncio.create_task(manager.run_batch(
        batch_id="batch-active-shutdown", offer_id=88, jobs=[job], disk_gb=150,
        template_hash="template", port=8188, runner=runner,
        verified_uploader=uploader,
    ))
    await started.wait()
    with pytest.raises(SessionLifecycleError, match="active batch work"):
        await manager.shutdown_instance(456)
    assert client.destroyed == []
    release.set()
    await task


@pytest.mark.asyncio
async def test_manual_shutdown_stops_failed_batch_instance(tmp_path):
    client = FakeVast()
    manager = GpuSessionManager(client=client, database_path=tmp_path / "state.sqlite")
    job = BatchJob("job-failed-shutdown", "science", {})

    async def runner(instance_id, job):
        raise RuntimeError("generation failed")

    async def uploader(job, path):
        return {"verified": True}

    with pytest.raises(RuntimeError, match="generation failed"):
        await manager.run_batch(
            batch_id="batch-manual-shutdown", offer_id=88, jobs=[job], disk_gb=150,
            template_hash="template", port=8188, runner=runner,
            verified_uploader=uploader,
        )

    result = await manager.shutdown_instance(456)
    assert result == {"instance_id": 456, "status": "manually_stopped"}
    assert client.destroyed == [456]
    assert manager.get_batch("batch-manual-shutdown")["status"] == "manually_stopped"
