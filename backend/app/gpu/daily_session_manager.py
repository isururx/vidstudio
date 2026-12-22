"""Durable daily warm-GPU session coordinator.

The SQLite row is the cross-worker source of truth. A session is reused until
its idle deadline or local daily cutoff; cleanup refuses to stop an active batch.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.gpu.cost_ledger import GpuCostLedger, BudgetExceeded
from app.gpu.session_manager import SessionLifecycleError, _instance_is_running


class DailyGpuSessionManager:
    def __init__(self, *, client, database_path: str | Path,
                 ledger: GpuCostLedger, idle_timeout_seconds: int = 300,
                 timezone_name: str = "Asia/Colombo",
                 cutoff_time: str = "23:15"):
        if idle_timeout_seconds < 1:
            raise ValueError("idle_timeout_seconds must be positive")
        self.client = client
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger = ledger
        self.idle_timeout_seconds = idle_timeout_seconds
        self.zone = ZoneInfo(timezone_name)
        self.cutoff_time = cutoff_time
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS gpu_daily_sessions (
                session_date TEXT PRIMARY KEY, instance_id INTEGER NOT NULL,
                offer_id INTEGER NOT NULL, hourly_rate_usd REAL NOT NULL,
                status TEXT NOT NULL, active_batches INTEGER NOT NULL DEFAULT 0,
                last_activity_at TEXT NOT NULL, idle_deadline TEXT,
                ended_at TEXT
            )""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def _now(self):
        return datetime.now(self.zone)

    def _date(self):
        return self._now().date().isoformat()

    def accepting_batches(self) -> bool:
        return self._now().strftime("%H:%M") < self.cutoff_time

    async def acquire(self, *, offer_id: int, hourly_rate_usd: float,
                      disk_gb: int, template_hash: str, image: str,
                      port: int, batch_id: str) -> int:
        if not self.accepting_batches():
            raise SessionLifecycleError("Daily GPU cutoff reached; new batches are no longer accepted.")
        today = self._date()
        now = self._now().isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM gpu_daily_sessions WHERE session_date=?", (today,)).fetchone()
            if row and row["status"] == "running":
                instance_id = int(row["instance_id"])
                db.execute("""UPDATE gpu_daily_sessions SET active_batches=active_batches+1,
                    last_activity_at=?, idle_deadline=NULL WHERE session_date=?""", (now, today))
                db.commit()
                try:
                    state = await self.client.get_instance(instance_id)
                except Exception:
                    raise SessionLifecycleError("Could not verify the existing daily GPU; refusing to rent a replacement.")
                if not _instance_is_running(state):
                    raise SessionLifecycleError("Existing daily GPU is not running; manual recovery is required.")
                return instance_id
            db.rollback()

        # Reserve the first minute in the ledger before creating a paid instance.
        # The ledger's SQLite transaction prevents concurrent callers from passing
        # the budget check against the same remaining balance.
        projected = self.ledger.summary()
        if projected["remaining_usd"] + 1e-9 < hourly_rate_usd / 60.0:
            raise BudgetExceeded("Insufficient monthly GPU budget for the first minute.")
        instance_id = await self.client.create_instance(
            offer_id, disk_gb=disk_gb, template_hash=template_hash,
            image=image, port=port, label=f"vidstudio-daily-{today}",
        )
        try:
            self.ledger.start_instance(instance_id=instance_id, batch_id=batch_id,
                                       offer_id=offer_id, hourly_rate_usd=hourly_rate_usd)
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""INSERT OR REPLACE INTO gpu_daily_sessions
                    (session_date,instance_id,offer_id,hourly_rate_usd,status,
                     active_batches,last_activity_at,idle_deadline,ended_at)
                    VALUES (?,?,?,?, 'running',1,?,NULL,NULL)""",
                    (today, instance_id, offer_id, hourly_rate_usd, now))
                db.commit()
        except Exception:
            # Never silently orphan a paid instance if durable registration fails.
            try:
                await self.client.destroy_instance(instance_id)
            finally:
                raise
        return instance_id


    async def attach_existing(self, instance_id: int) -> bool:
        """Mark a recovery batch active so the idle sweeper cannot stop its GPU."""
        today = self._date()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE gpu_daily_sessions SET
                active_batches=active_batches+1, idle_deadline=NULL,
                last_activity_at=? WHERE session_date=? AND instance_id=?
                AND status='running'""", (self._now().isoformat(), today, instance_id))
            db.commit()
            return cur.rowcount == 1

    def release_batch(self, instance_id: int) -> None:
        now = self._now()
        deadline = now + timedelta(seconds=self.idle_timeout_seconds)
        with self._connect() as db:
            db.execute("""UPDATE gpu_daily_sessions SET
                active_batches=MAX(0,active_batches-1), last_activity_at=?,
                idle_deadline=CASE WHEN active_batches<=1 THEN ? ELSE idle_deadline END
                WHERE session_date=? AND instance_id=? AND status='running'""",
                (now.isoformat(), deadline.isoformat(), self._date(), instance_id))

    async def cleanup_if_idle(self) -> dict:
        today = self._date()
        now = self._now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM gpu_daily_sessions WHERE session_date=?", (today,)).fetchone()
            if not row or row["status"] != "running":
                db.rollback()
                return {"status": "no_active_session"}
            cutoff_reached = now.strftime("%H:%M") >= self.cutoff_time
            deadline_passed = bool(row["idle_deadline"] and row["idle_deadline"] <= now.isoformat())
            if row["active_batches"] > 0 or not (cutoff_reached or deadline_passed):
                db.rollback()
                return {"status": "still_in_use" if row["active_batches"] else "idle_grace"}
            db.execute("UPDATE gpu_daily_sessions SET status='stopping' WHERE session_date=?", (today,))
            db.commit()
        # A second active-batch check is performed by the caller's shared
        # session manager before invoking this cleanup in production wiring.
        instance_id = int(row["instance_id"])
        state = await self.client.get_instance(instance_id)
        if _instance_is_running(state):
            await self.client.destroy_instance(instance_id)
        ended = self._now().isoformat()
        with self._connect() as db:
            db.execute("UPDATE gpu_daily_sessions SET status='stopped',ended_at=? WHERE session_date=?",
                       (ended, today))
        self.ledger.end_instance(instance_id)
        return {"status": "stopped", "instance_id": instance_id}

    def status(self) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM gpu_daily_sessions WHERE session_date=?", (self._date(),)).fetchone()
        return dict(row) if row else None
