"""Safe, batch-oriented GPU session lifecycle orchestration.

Provider and ComfyUI operations are injected. This module owns durable job
states and the fail-closed rule: a GPU is destroyed only after every output
has been explicitly verified by the uploader.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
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
    async def destroy_instance(self, instance_id: int) -> None: ...


Runner = Callable[[int, BatchJob], Awaitable[list[Path]]]
VerifiedUploader = Callable[[BatchJob, Path], Awaitable[dict[str, Any]]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class GpuSessionManager:
    """Run a batch on one rented GPU and fail closed on output persistence."""

    def __init__(self, *, client: VastLifecycleClient, database_path: str | Path):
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
                   instance_id: int | None = None, error: str | None = None) -> None:
        with self._connect() as db:
            db.execute(
                """UPDATE gpu_batches SET status=?, instance_id=COALESCE(?, instance_id),
                   error=?, updated_at=? WHERE batch_id=?""",
                (status, instance_id, error, _now(), batch_id),
            )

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
    ) -> dict[str, Any]:
        if not batch_id or not jobs:
            raise ValueError("batch_id and at least one job are required.")
        if len({job.job_id for job in jobs}) != len(jobs):
            raise ValueError("job_id values must be unique within a batch.")
        if self._batch(batch_id) is not None:
            raise SessionLifecycleError(f"Batch already exists: {batch_id}")

        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO gpu_batches
                   (batch_id, offer_id, status, created_at, updated_at)
                   VALUES (?, ?, 'provisioning', ?, ?)""",
                (batch_id, offer_id, now, now),
            )
            db.executemany(
                """INSERT INTO gpu_batch_jobs
                   (batch_id, job_id, page_id, status, updated_at)
                   VALUES (?, ?, ?, 'queued', ?)""",
                [(batch_id, job.job_id, job.page_id, now) for job in jobs],
            )

        instance_id = None
        try:
            instance_id = await self.client.create_instance(
                offer_id, disk_gb=disk_gb, template_hash=template_hash,
                image=image, port=port, label=f"vidstudio-{batch_id}",
            )
            self._set_batch(batch_id, "running", instance_id=instance_id)

            for job in jobs:
                self._set_job(batch_id, job.job_id, "generating")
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
                self._set_job(
                    batch_id, job.job_id, "uploaded_verified", outputs=verified
                )

            snapshot = self.get_batch(batch_id)
            if not snapshot or any(
                job["status"] != "uploaded_verified" for job in snapshot["jobs"]
            ):
                raise SessionLifecycleError(
                    "Refusing GPU destruction: not all outputs are verified."
                )
            self._set_batch(batch_id, "destroying")
            await self.client.destroy_instance(instance_id)
            self._set_batch(batch_id, "completed")
            return self.get_batch(batch_id) or {}
        except Exception as exc:
            # Keep the instance alive on generation/upload/verification errors.
            # Persist its ID so an operator can retry or recover it.
            self._set_batch(
                batch_id, "failed_retryable" if instance_id else "provision_failed",
                instance_id=instance_id, error=str(exc),
            )
            raise
