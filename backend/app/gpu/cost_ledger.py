"""Durable monthly GPU cost ledger."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class BudgetExceeded(RuntimeError):
    pass


class GpuCostLedger:
    def __init__(self, database_path: str | Path, monthly_budget_usd: float = 15.0):
        if monthly_budget_usd < 0:
            raise ValueError("monthly_budget_usd must be non-negative")
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.monthly_budget_usd = float(monthly_budget_usd)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS gpu_cost_sessions (
                    instance_id INTEGER PRIMARY KEY,
                    batch_id TEXT NOT NULL,
                    offer_id INTEGER NOT NULL,
                    hourly_rate_usd REAL NOT NULL CHECK(hourly_rate_usd >= 0),
                    started_at TEXT NOT NULL,
                    ended_at TEXT
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS gpu_cost_reservations (
                    reservation_id TEXT PRIMARY KEY,
                    reserved_usd REAL NOT NULL CHECK(reserved_usd >= 0),
                    hourly_rate_usd REAL NOT NULL CHECK(hourly_rate_usd >= 0),
                    status TEXT NOT NULL,
                    instance_id INTEGER,
                    created_at TEXT NOT NULL,
                    released_at TEXT
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _cost(rate: float, start: datetime, end: datetime) -> float:
        return max(0.0, (end - start).total_seconds()) / 3600.0 * rate

    def _month_cost(self, db, now: datetime) -> float:
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        rows = db.execute("SELECT * FROM gpu_cost_sessions").fetchall()
        total = 0.0
        for row in rows:
            start = max(_parse(row["started_at"]), month_start)
            end = min(_parse(row["ended_at"]) if row["ended_at"] else now, now)
            if end > start:
                total += self._cost(row["hourly_rate_usd"], start, end)
        return total

    def reserve_budget(self, *, reservation_id: str, hourly_rate_usd: float) -> float:
        """Atomically reserve the remaining monthly balance before renting a GPU."""
        if not reservation_id or hourly_rate_usd < 0:
            raise ValueError("A reservation ID and non-negative hourly rate are required.")
        now = _utc_now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT reserved_usd,status FROM gpu_cost_reservations WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            if existing and existing["status"] == "active":
                db.commit()
                return float(existing["reserved_usd"])
            spent = self._month_cost(db, now)
            reserved = db.execute(
                "SELECT COALESCE(SUM(reserved_usd),0) AS total FROM gpu_cost_reservations WHERE status='active'"
            ).fetchone()["total"]
            available = self.monthly_budget_usd - spent - float(reserved or 0)
            if available <= 0 or hourly_rate_usd > available + 1e-9:
                db.rollback()
                raise BudgetExceeded(
                    f"Monthly GPU budget admission denied: ${available:.4f} remains after active reservations."
                )
            db.execute(
                """INSERT INTO gpu_cost_reservations
                   (reservation_id,reserved_usd,hourly_rate_usd,status,created_at)
                   VALUES (?,?,?,'active',?)
                   ON CONFLICT(reservation_id) DO UPDATE SET
                     reserved_usd=excluded.reserved_usd,hourly_rate_usd=excluded.hourly_rate_usd,
                     status='active',instance_id=NULL,released_at=NULL""",
                (reservation_id, available, hourly_rate_usd, now.isoformat()),
            )
            db.commit()
            return float(available)

    def release_reservation(self, reservation_id: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE gpu_cost_reservations SET status='released',released_at=? WHERE reservation_id=? AND status='active'",
                (_utc_now().isoformat(), reservation_id),
            )

    def start_instance(self, *, instance_id: int, batch_id: str,
                       offer_id: int, hourly_rate_usd: float,
                       started_at: datetime | None = None) -> None:
        if hourly_rate_usd < 0:
            raise ValueError("hourly_rate_usd must be non-negative")
        now = started_at or _utc_now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM gpu_cost_sessions WHERE instance_id=?",
                          (instance_id,)).fetchone():
                db.rollback()
                return
            current = self._month_cost(db, now)
            minimum_reserve = hourly_rate_usd / 60.0
            if current + minimum_reserve > self.monthly_budget_usd + 1e-9:
                db.rollback()
                raise BudgetExceeded(
                    f"Monthly GPU budget would be exceeded ({current:.4f} spent, "
                    f"{self.monthly_budget_usd:.2f} limit)."
                )
            db.execute(
                """INSERT INTO gpu_cost_sessions
                   (instance_id,batch_id,offer_id,hourly_rate_usd,started_at)
                   VALUES (?,?,?,?,?)""",
                (instance_id, batch_id, offer_id, hourly_rate_usd, now.isoformat()),
            )
            db.commit()

    def end_instance(self, instance_id: int, ended_at: datetime | None = None) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE gpu_cost_sessions SET ended_at=COALESCE(ended_at, ?) WHERE instance_id=?",
                ((ended_at or _utc_now()).isoformat(), instance_id),
            )

    def summary(self, now: datetime | None = None) -> dict:
        instant = now or _utc_now()
        with self._connect() as db:
            spent = self._month_cost(db, instant)
            active = db.execute(
                "SELECT COUNT(*) AS n FROM gpu_cost_sessions WHERE ended_at IS NULL"
            ).fetchone()["n"]
            reserved = db.execute(
                "SELECT COALESCE(SUM(reserved_usd),0) AS total FROM gpu_cost_reservations WHERE status='active'"
            ).fetchone()["total"]
        return {
            "month": instant.strftime("%Y-%m"),
            "budget_usd": self.monthly_budget_usd,
            "spent_usd": round(spent, 6),
            "remaining_usd": round(max(0.0, self.monthly_budget_usd - spent), 6),
            "reserved_usd": round(float(reserved or 0), 6),
            "available_to_reserve_usd": round(max(0.0, self.monthly_budget_usd - spent - float(reserved or 0)), 6),
            "active_instances": active,
            "budget_exceeded": spent > self.monthly_budget_usd,
        }
