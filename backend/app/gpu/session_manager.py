"""Safe, batch-oriented GPU session lifecycle orchestration.

Provider and ComfyUI operations are injected. GPU teardown is fail-closed:
every output must be verified before destruction. Existing failed batches can
resume on their original, confirmed-running instance.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol


class SessionLifecycleError(RuntimeError):
    pass


@dataclass(frozen=True)
class BatchJob:
    job_id: str
    page_id: str
    payload: dict[str, Any]


class VastLifecycleClient(Protocol):
    async def create_instance(self, offer_id: int, *, disk_gb: int,
                              template_hash: str = "", image: str = "",
                              port: int = 8188, label: str = "vidstudio-batch") -> int: ...
    async def get_instance(self, instance_id: int) -> dict[str, Any]: ...
    async def destroy_instance(self, instance_id: int) -> None: ...


Runner = Callable[[int, BatchJob], Awaitable[list[Path]]]
VerifiedUploader = Callable[[BatchJob, Path], Awaitable[dict[str, Any]]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _instance_is_running(instance: dict[str, Any]) -> bool:
    """Only resume when Vast explicitly reports a running instance."""
    states = (
        instance.get("actual_status"),
        instance.get("status"),
        instance.get("cur_state"),
    )
    return any(isinstance(value, str) and value.lower() == "running" for value in states)


class GpuSessionManager:
    """Run a batch on one rented GPU and fail closed on output persistence."""

    def __init__(self, *, client: VastLifecycleClient, database_path: str | Path, lease_seconds: int = 120, heartbeat_seconds: int = 30):
        if lease_seconds < 30 or heartbeat_seconds < 1 or heartbeat_seconds >= lease_seconds:
            raise ValueError("Invalid GPU session lease/heartbeat interval.")
        self.lease_seconds = lease_seconds
        self.heartbeat_seconds = heartbeat_seconds
        self.client = client
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path)
        db.row_factory = sqlite3.Row
        return db

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS gpu_batches (
                    batch_id TEXT PRIMARY KEY, instance_id INTEGER,
                    offer_id INTEGER NOT NULL, status TEXT NOT NULL,
                    error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(gpu_batches)")}
            for name, sql_type in (("lease_owner", "TEXT"), ("lease_expires_at", "TEXT"), ("heartbeat_at", "TEXT")):
                if name not in columns:
                    db.execute(f"ALTER TABLE gpu_batches ADD COLUMN {name} {sql_type}")
            db.execute("""
                CREATE TABLE IF NOT EXISTS gpu_batch_jobs (
                    batch_id TEXT NOT NULL, job_id TEXT NOT NULL,
                    page_id TEXT NOT NULL, status TEXT NOT NULL,
                    outputs_json TEXT NOT NULL DEFAULT '[]', error TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (batch_id, job_id),
                    FOREIGN KEY (batch_id) REFERENCES gpu_batches(batch_id)
                )
            """)

    def _batch(self, batch_id: str):
        with self._connect() as db:
            return db.execute(
                "SELECT * FROM gpu_batches WHERE batch_id=?", (batch_id,)
            ).fetchone()

    def _set_batch(self, batch_id: str, status: str, *,
                   instance_id: int | None = None, error: str | None = None,
                   release_lease: bool = False) -> None:
        with self._connect() as db:
            db.execute(
                """UPDATE gpu_batches SET status=?, instance_id=COALESCE(?, instance_id),
                   error=?, updated_at=?,
                   lease_owner=CASE WHEN ? THEN NULL ELSE lease_owner END,
                   lease_expires_at=CASE WHEN ? THEN NULL ELSE lease_expires_at END
                   WHERE batch_id=?""",
                (status, instance_id, error, _now(), int(release_lease),
                 int(release_lease), batch_id),
            )

    def _claim_lease(self, batch_id: str, owner: str) -> bool:
        now = datetime.now(timezone.utc)
        expiry = (now + timedelta(seconds=self.lease_seconds)).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status, lease_owner, lease_expires_at FROM gpu_batches WHERE batch_id=?",
                (batch_id,),
            ).fetchone()
            if row is None or row["status"] not in {"failed_retryable", "running", "resuming"}:
                db.rollback()
                return False
            active = row["lease_expires_at"] and row["lease_expires_at"] > now.isoformat()
            if active and row["lease_owner"] != owner:
                db.rollback()
                return False
            db.execute(
                """UPDATE gpu_batches SET lease_owner=?, lease_expires_at=?,
                   heartbeat_at=?, updated_at=? WHERE batch_id=?""",
                (owner, expiry, now.isoformat(), now.isoformat(), batch_id),
            )
            db.commit()
            return True

    async def _wait_and_claim_lease(self, batch_id: str, owner: str) -> bool:
        # Wait for the previous worker heartbeat to expire after a hard crash.
        deadline = datetime.now(timezone.utc) + timedelta(seconds=self.lease_seconds + 5)
        while datetime.now(timezone.utc) < deadline:
            if self._claim_lease(batch_id, owner):
                return True
            await asyncio.sleep(min(2, self.heartbeat_seconds))
        return False
    def _heartbeat(self, batch_id: str, owner: str) -> bool:
        now = datetime.now(timezone.utc)
        expiry = (now + timedelta(seconds=self.lease_seconds)).isoformat()
        with self._connect() as db:
            cur = db.execute(
                """UPDATE gpu_batches SET lease_expires_at=?, heartbeat_at=?, updated_at=?
                   WHERE batch_id=? AND lease_owner=?""",
                (expiry, now.isoformat(), now.isoformat(), batch_id, owner),
            )
            return cur.rowcount == 1

    async def _process_with_heartbeat(self, *, batch_id: str, owner: str,
                                      instance_id: int, jobs: list[BatchJob],
                                      runner: Runner, verified_uploader: VerifiedUploader,
                                      keep_instance_alive: bool = False):
        async def pulse():
            while True:
                await asyncio.sleep(self.heartbeat_seconds)
                if not self._heartbeat(batch_id, owner):
                    raise SessionLifecycleError("GPU session lease was lost; stopping batch safely.")

        heartbeat_task = asyncio.create_task(pulse())
        work_task = asyncio.create_task(self._process_jobs(
            batch_id=batch_id, instance_id=instance_id, jobs=jobs,
            runner=runner, verified_uploader=verified_uploader,
            keep_instance_alive=keep_instance_alive,
        ))
        try:
            done, _ = await asyncio.wait(
                {heartbeat_task, work_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if heartbeat_task in done:
                error = heartbeat_task.exception()
                if error is not None:
                    work_task.cancel()
                    try:
                        await work_task
                    except asyncio.CancelledError:
                        pass
                    raise error
            return await work_task
        finally:
            heartbeat_task.cancel()
            if not work_task.done():
                work_task.cancel()
            for task in (heartbeat_task, work_task):
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    def _set_job(self, batch_id: str, job_id: str, status: str, *,
                 outputs: list[dict[str, Any]] | None = None,
                 error: str | None = None) -> None:
        with self._connect() as db:
            db.execute(
                """UPDATE gpu_batch_jobs SET status=?, outputs_json=?, error=?, updated_at=?
                   WHERE batch_id=? AND job_id=?""",
                (status, json.dumps(outputs or []), error, _now(), batch_id, job_id),
            )

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        batch = self._batch(batch_id)
        if batch is None:
            return None
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM gpu_batch_jobs WHERE batch_id=? ORDER BY job_id",
                (batch_id,),
            ).fetchall()
        return {
            "batch_id": batch["batch_id"], "instance_id": batch["instance_id"],
            "offer_id": batch["offer_id"], "status": batch["status"],
            "error": batch["error"],
            "jobs": [{**dict(row), "outputs": json.loads(row["outputs_json"])}
                     for row in rows],
        }

    async def run_batch(
        self, *, batch_id: str, offer_id: int, jobs: list[BatchJob],
        disk_gb: int, template_hash: str, port: int,
        runner: Runner, verified_uploader: VerifiedUploader, image: str = "",
        lease_owner: str | None = None,
        existing_instance_id: int | None = None,
        keep_instance_alive: bool = False,
    ) -> dict[str, Any]:
        if not batch_id or not jobs:
            raise ValueError("batch_id and at least one job are required.")
        if len({job.job_id for job in jobs}) != len(jobs):
            raise ValueError("job_id values must be unique within a batch.")

        owner = lease_owner or f"local:{uuid.uuid4().hex}"
        existing = self._batch(batch_id)
        if existing is not None:
            return await self._resume_existing_batch(
                batch_id=batch_id, offer_id=offer_id, jobs=jobs,
                runner=runner, verified_uploader=verified_uploader,
                lease_owner=owner, keep_instance_alive=keep_instance_alive,
            )

        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO gpu_batches
                   (batch_id, offer_id, status, created_at, updated_at, lease_owner, lease_expires_at, heartbeat_at)
                   VALUES (?, ?, 'provisioning', ?, ?, ?, ?, ?)""",
                (batch_id, offer_id, now, now, owner, (datetime.now(timezone.utc) + timedelta(seconds=self.lease_seconds)).isoformat(), now),
            )
            db.executemany(
                """INSERT INTO gpu_batch_jobs
                   (batch_id, job_id, page_id, status, updated_at)
                   VALUES (?, ?, ?, 'queued', ?)""",
                [(batch_id, job.job_id, job.page_id, now) for job in jobs],
            )

        instance_id = None
        try:
            instance_id = existing_instance_id
            if instance_id is None:
                instance_id = await self.client.create_instance(
                    offer_id, disk_gb=disk_gb, template_hash=template_hash,
                    image=image, port=port, label=f"vidstudio-{batch_id}",
                )
            self._set_batch(batch_id, "running", instance_id=instance_id)
            return await self._process_with_heartbeat(
                batch_id=batch_id, instance_id=instance_id, jobs=jobs,
                owner=owner, runner=runner, verified_uploader=verified_uploader,
                keep_instance_alive=keep_instance_alive,
            )
        except Exception as exc:
            self._set_batch(
                batch_id, "failed_retryable" if instance_id else "provision_failed",
                instance_id=instance_id, error=str(exc), release_lease=True,
            )
            raise


    async def shutdown_instance(self, instance_id: int) -> dict[str, Any]:
        """Manually shut down a persisted GPU only when no batch is actively using it."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT batch_id, status FROM gpu_batches WHERE instance_id=?",
                (instance_id,),
            ).fetchall()
            if not rows:
                db.rollback()
                raise SessionLifecycleError("No VidStudio batch is associated with this GPU instance.")
            active = [row["batch_id"] for row in rows
                      if row["status"] in {"provisioning", "running", "resuming", "destroying"}]
            if active:
                db.rollback()
                raise SessionLifecycleError(
                    "GPU shutdown refused: active batch work or cleanup is in progress."
                )
            db.commit()

        # Re-check provider state before issuing a destructive request.
        instance = await self.client.get_instance(instance_id)
        if not _instance_is_running(instance):
            raise SessionLifecycleError(
                "GPU is not explicitly reported as running; no shutdown request was sent."
            )
        await self.client.destroy_instance(instance_id)
        now = _now()
        with self._connect() as db:
            db.execute(
                """UPDATE gpu_batches SET status='manually_stopped', error=NULL,
                   updated_at=?, lease_owner=NULL, lease_expires_at=NULL
                   WHERE instance_id=? AND status IN ('failed_retryable','recovery_blocked')""",
                (now, instance_id),
            )
        return {"instance_id": instance_id, "status": "manually_stopped"}

    async def _resume_existing_batch(
        self, *, batch_id: str, offer_id: int, jobs: list[BatchJob],
        runner: Runner, verified_uploader: VerifiedUploader, lease_owner: str,
        keep_instance_alive: bool = False,
    ) -> dict[str, Any]:
        snapshot = self.get_batch(batch_id)
        assert snapshot is not None
        if snapshot["offer_id"] != offer_id:
            raise SessionLifecycleError("Resume rejected: offer_id does not match the original batch.")
        if snapshot["status"] == "completed":
            return snapshot
        instance_id = snapshot["instance_id"]
        if not instance_id:
            raise SessionLifecycleError(
                "Resume rejected: the original batch has no persisted GPU instance. Manual review required."
            )
        expected = {row["job_id"]: row["page_id"] for row in snapshot["jobs"]}
        supplied = {job.job_id: job.page_id for job in jobs}
        if expected != supplied:
            raise SessionLifecycleError(
                "Resume rejected: supplied job IDs/pages do not match the persisted batch."
            )
        if snapshot["status"] not in {"failed_retryable", "running", "resuming"}:
            raise SessionLifecycleError(
                f"Resume rejected for batch state '{snapshot['status']}'. Manual review required."
            )
        if not await self._wait_and_claim_lease(batch_id, lease_owner):
            raise SessionLifecycleError(
                "Batch is already owned by a live worker, or its state cannot be safely reclaimed."
            )
        try:
            instance = await self.client.get_instance(int(instance_id))
        except Exception as exc:
            self._set_batch(batch_id, "recovery_blocked", error=f"Could not inspect original GPU: {exc}", release_lease=True)
            raise SessionLifecycleError(
                "Could not confirm the original GPU state; no replacement GPU was rented."
            ) from exc
        if not _instance_is_running(instance):
            self._set_batch(
                batch_id, "recovery_blocked",
                error="Original GPU is not explicitly reported as running; manual review required.", release_lease=True,
            )
            raise SessionLifecycleError(
                "Original GPU is not confirmed running. No replacement GPU was rented."
            )
        self._set_batch(batch_id, "resuming", instance_id=int(instance_id))
        try:
            return await self._process_with_heartbeat(
                batch_id=batch_id, instance_id=int(instance_id), jobs=jobs,
                owner=lease_owner, runner=runner, verified_uploader=verified_uploader,
                keep_instance_alive=keep_instance_alive,
            )
        except Exception as exc:
            self._set_batch(batch_id, "failed_retryable", instance_id=int(instance_id), error=str(exc), release_lease=True)
            raise

    async def _process_jobs(
        self, *, batch_id: str, instance_id: int, jobs: list[BatchJob],
        runner: Runner, verified_uploader: VerifiedUploader,
        keep_instance_alive: bool = False,
    ) -> dict[str, Any]:
        snapshot = self.get_batch(batch_id) or {}
        statuses = {row["job_id"]: row["status"] for row in snapshot.get("jobs", [])}
        for job in jobs:
            if statuses.get(job.job_id) == "uploaded_verified":
                continue
            self._set_job(batch_id, job.job_id, "generating", error=None)
            files = await runner(instance_id, job)
            if not files:
                raise SessionLifecycleError(f"Job {job.job_id} produced no output files.")
            self._set_job(batch_id, job.job_id, "uploading")
            verified = []
            for output in files:
                result = await verified_uploader(job, Path(output))
                if result.get("verified") is not True:
                    raise SessionLifecycleError(
                        f"Output was not verified for job {job.job_id}: {output}"
                    )
                verified.append(result)
            self._set_job(batch_id, job.job_id, "uploaded_verified", outputs=verified)

        snapshot = self.get_batch(batch_id)
        if not snapshot or any(
            job["status"] != "uploaded_verified" for job in snapshot["jobs"]
        ):
            raise SessionLifecycleError(
                "Refusing GPU destruction: not all outputs are verified."
            )
        if keep_instance_alive:
            self._set_batch(batch_id, "completed", release_lease=True)
            return self.get_batch(batch_id) or {}
        self._set_batch(batch_id, "destroying")
        await self.client.destroy_instance(instance_id)
        self._set_batch(batch_id, "completed", release_lease=True)
        return self.get_batch(batch_id) or {}
