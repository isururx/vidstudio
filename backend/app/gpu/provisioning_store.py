"""Durable status records for pre-generation GPU provisioning."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class ProvisioningError(RuntimeError):
    pass


class InstanceProvisioningStore:
    def __init__(self, database_path: str | Path, timeout_seconds: int = 360):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout_seconds = timeout_seconds
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS gpu_provisioning (
                session_id TEXT PRIMARY KEY, offer_id INTEGER NOT NULL,
                status TEXT NOT NULL, stage TEXT NOT NULL, progress INTEGER NOT NULL,
                instance_id INTEGER, started_at TEXT NOT NULL, deadline_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, error TEXT, details_json TEXT NOT NULL
            )""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def create(self, offer_id: int, *, offer_snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        session_id = uuid.uuid4().hex
        with self._connect() as db:
            db.execute(
                """INSERT INTO gpu_provisioning
                (session_id,offer_id,status,stage,progress,started_at,deadline_at,updated_at,details_json)
                VALUES (?,?,'queued','queued',0,?,?,?,?)""",
                (session_id, offer_id, now.isoformat(),
                 (now + timedelta(seconds=self.timeout_seconds)).isoformat(), now.isoformat(),
                 json.dumps({'selected_offer': offer_snapshot} if offer_snapshot else {})),
            )
        return self.get(session_id)

    def update(self, session_id: str, *, status: str | None = None,
               stage: str | None = None, progress: int | None = None,
               instance_id: int | None = None, error: str | None = None,
               details: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM gpu_provisioning WHERE session_id=?", (session_id,)).fetchone()
            if row is None:
                raise ProvisioningError("Provisioning session was not found.")
            merged = json.loads(row["details_json"])
            if details:
                merged.update(details)
            db.execute(
                """UPDATE gpu_provisioning SET status=?,stage=?,progress=?,
                instance_id=COALESCE(?,instance_id),error=?,details_json=?,updated_at=?
                WHERE session_id=?""",
                (status or row["status"], stage or row["stage"],
                 progress if progress is not None else row["progress"], instance_id,
                 error, json.dumps(merged), datetime.now(timezone.utc).isoformat(), session_id),
            )
        return self.get(session_id)

    def get(self, session_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM gpu_provisioning WHERE session_id=?", (session_id,)).fetchone()
        if row is None:
            raise ProvisioningError("Provisioning session was not found.")
        return {
            "session_id": row["session_id"], "offer_id": row["offer_id"],
            "status": row["status"], "stage": row["stage"], "progress": row["progress"],
            "instance_id": row["instance_id"], "started_at": row["started_at"],
            "deadline_at": row["deadline_at"], "updated_at": row["updated_at"],
            "error": row["error"], "details": json.loads(row["details_json"]),
        }


    def latest_ready(self) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT session_id FROM gpu_provisioning WHERE status='ready' ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return self.get(row["session_id"]) if row else None
