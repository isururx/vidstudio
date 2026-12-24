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
        return True

    async def acquire(self, *, offer_id: int, hourly_rate_usd: float,
                      disk_gb: int, template_hash: str, image: str,
                      port: int, batch_id: str) -> int:
        if not self.accepting_batches():
            raise SessionLifecycleError("Daily GPU cutoff reached; new batches are no longer accepted.")
        today = self._date()
        now = self._now().isoformat()

        # Claim today's session row before making any provider call. BEGIN
        # IMMEDIATE serializes competing Celery workers across processes.
        creator = False
        instance_id = None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM gpu_daily_sessions WHERE session_date=?", (today,)
            ).fetchone()
            if row is None:
                db.execute(
                    """INSERT INTO gpu_daily_sessions
                       (session_date,instance_id,offer_id,hourly_rate_usd,status,
                        active_batches,last_activity_at,idle_deadline,ended_at)
                       VALUES (?, -1, ?, ?, 'provisioning', 1, ?, NULL, NULL)""",
                    (today, offer_id, hourly_rate_usd, now),
                )
                db.commit()
                creator = True
            elif row["status"] == "running":
                instance_id = int(row["instance_id"])
                db.execute(
                    """UPDATE gpu_daily_sessions SET active_batches=active_batches+1,
                       last_activity_at=?, idle_deadline=NULL
                       WHERE session_date=? AND status='running'""",
                    (now, today),
                )
                db.commit()
            elif row["status"] == "provisioning":
                db.rollback()
                raise SessionLifecycleError(
                    "Daily GPU provisioning is already owned by another worker; retry this batch shortly."
                )
            elif row["status"] in {"provision_failed", "stopped", "budget_blocked"}:
                # Permit a fresh user-selected GPU after a terminal failed/stopped session.
                # Running/provisioning sessions remain protected from duplicate rentals.
                db.execute(
                    """UPDATE gpu_daily_sessions SET instance_id=-1, offer_id=?,
                       hourly_rate_usd=?, status='provisioning', active_batches=1,
                       last_activity_at=?, idle_deadline=NULL, ended_at=NULL
                       WHERE session_date=?""",
                    (offer_id, hourly_rate_usd, now, today),
                )
                db.commit()
                creator = True
            else:
                db.rollback()
                raise SessionLifecycleError(
                    f"GPU session is {row['status']}; cannot start another rental while its state is active or uncertain."
                )

        if not creator:
            try:
                state = await self.client.get_instance(instance_id)
            except Exception as exc:
                self.release_batch(instance_id)
                raise SessionLifecycleError(
                    "Could not verify the existing daily GPU; refusing to rent a replacement."
                ) from exc
            if not _instance_is_running(state):
                # Provider returned no running contract (for example
                # {"instances": null}). Reconcile the stale daily row only
                # when this is the sole active acquisition; never overwrite a
                # session that another batch may still be using.
                self.release_batch(instance_id)
                with self._connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute(
                        "SELECT active_batches,status FROM gpu_daily_sessions WHERE session_date=?",
                        (today,),
                    ).fetchone()
                    if not row or row["status"] != "running" or int(row["active_batches"]) != 0:
                        db.rollback()
                        raise SessionLifecycleError(
                            "Stale GPU record found, but other batches may still be attached; manual review required."
                        )
                    db.execute(
                        """UPDATE gpu_daily_sessions SET instance_id=-1, offer_id=?,
                           hourly_rate_usd=?, status='provisioning', active_batches=1,
                           last_activity_at=?, idle_deadline=NULL, ended_at=NULL
                           WHERE session_date=? AND status='running' AND active_batches=0""",
                        (offer_id, hourly_rate_usd, self._now().isoformat(), today),
                    )
                    db.commit()
                self.ledger.end_instance(instance_id)
                self.ledger.release_reservation(f"daily:{today}")
                creator = True
            else:
                return instance_id

        # No VidStudio monthly budget gate. Vast.ai account balance and provider rules still apply.
        reservation_id = f"daily:{today}"
        instance_id = None
        try:
            instance_id = await self.client.create_instance(
                offer_id, disk_gb=disk_gb, template_hash=template_hash,
                image=image, port=port, label=f"vidstudio-daily-{today}",
            )
            self.ledger.start_instance(
                instance_id=instance_id, batch_id=batch_id,
                offer_id=offer_id, hourly_rate_usd=hourly_rate_usd,
            )
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    """UPDATE gpu_daily_sessions SET instance_id=?, status='running',
                       last_activity_at=? WHERE session_date=? AND status='provisioning'""",
                    (instance_id, self._now().isoformat(), today),
                )
                db.commit()
            return instance_id
        except Exception:
            # If creation succeeded but durable registration failed, make a best
            # effort to stop billing. Keep a failed row so another worker cannot
            # blindly create a replacement while the outcome is uncertain.
            if instance_id is not None:
                try:
                    await self.client.destroy_instance(instance_id)
                    self.ledger.end_instance(instance_id)
                    self.ledger.release_reservation(reservation_id)
                except Exception:
                    pass
            with self._connect() as db:
                db.execute(
                    "UPDATE gpu_daily_sessions SET status='provision_failed' WHERE session_date=? AND status='provisioning'",
                    (today,),
                )
            raise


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
            instance_id = int(row["instance_id"])
            # Reconcile against durable batch state as a second safety barrier:
            # counters alone are not sufficient after a worker crash.
            try:
                active_rows = db.execute(
                    """SELECT COUNT(*) AS n FROM gpu_batches
                       WHERE instance_id=? AND status IN
                       ('provisioning','running','resuming','destroying')""",
                    (instance_id,),
                ).fetchone()
                if active_rows and active_rows["n"]:
                    db.rollback()
                    return {"status": "still_in_use"}
            except sqlite3.OperationalError:
                # A deployment without the batch table must fail closed.
                db.rollback()
                return {"status": "batch_state_unavailable"}
            db.execute("UPDATE gpu_daily_sessions SET status='stopping' WHERE session_date=? AND status='running'", (today,))
            db.commit()

        try:
            state = await self.client.get_instance(instance_id)
            if _instance_is_running(state):
                await self.client.destroy_instance(instance_id)
            else:
                # Do not claim success or close billing without provider proof.
                raise SessionLifecycleError("Vast did not confirm the GPU as running; manual reconciliation required.")
        except Exception:
            with self._connect() as db:
                db.execute(
                    """UPDATE gpu_daily_sessions SET status='running',
                       idle_deadline=? WHERE session_date=? AND status='stopping'""",
                    ((self._now() + timedelta(seconds=self.idle_timeout_seconds)).isoformat(), today),
                )
            raise

        ended = self._now().isoformat()
        with self._connect() as db:
            db.execute("UPDATE gpu_daily_sessions SET status='stopped',ended_at=? WHERE session_date=? AND status='stopping'",
                       (ended, today))
        self.ledger.end_instance(instance_id)
        self.ledger.release_reservation(f"daily:{today}")
        return {"status": "stopped", "instance_id": instance_id}

    def status(self) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM gpu_daily_sessions WHERE session_date=?", (self._date(),)).fetchone()
        return dict(row) if row else None
