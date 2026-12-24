"""Centralized, cached and quota-limited Vast.ai offer discovery."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import Settings
from app.gpu.schemas import GpuOffer
from app.gpu.vast_client import VastApiError, VastClient


class OfferSearchLimitError(RuntimeError):
    """Raised when the configured daily Vast.ai search budget is exhausted."""


class OfferSearchManager:
    def __init__(
        self,
        database_path: str | Path,
        *,
        daily_search_limit: int = 10,
        daily_row_limit: int = 1000,
        cache_ttl_seconds: int = 1800,
    ) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.daily_search_limit = daily_search_limit
        self.daily_row_limit = daily_row_limit
        self.cache_ttl_seconds = cache_ttl_seconds
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=30000")
            db.execute("""CREATE TABLE IF NOT EXISTS vast_offer_search_budget (
                day TEXT PRIMARY KEY,
                searches INTEGER NOT NULL DEFAULT 0,
                rows INTEGER NOT NULL DEFAULT 0
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS vast_offer_search_cache (
                cache_key TEXT PRIMARY KEY,
                offers_json TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            )""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        return db

    async def search(self, settings: Settings, *, limit: int = 100) -> list[GpuOffer]:
        limit = max(1, min(int(limit), 100))
        cache_key = f"offers:{limit}"
        now = datetime.now(timezone.utc)
        today = now.date().isoformat()

        # Check cache and reserve quota in a short transaction. Never hold a
        # SQLite write lock while waiting for the remote Vast.ai API.
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cached = db.execute(
                "SELECT offers_json,fetched_at FROM vast_offer_search_cache WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
            if cached:
                fetched_at = datetime.fromisoformat(cached["fetched_at"])
                if now - fetched_at < timedelta(seconds=self.cache_ttl_seconds):
                    db.commit()
                    return [GpuOffer.model_validate(item) for item in json.loads(cached["offers_json"])]

            budget = db.execute(
                "SELECT searches,rows FROM vast_offer_search_budget WHERE day=?", (today,)
            ).fetchone()
            searches = int(budget["searches"]) if budget else 0
            rows = int(budget["rows"]) if budget else 0
            if searches >= self.daily_search_limit or rows + limit > self.daily_row_limit:
                db.rollback()
                raise OfferSearchLimitError(
                    f"Daily Vast.ai search budget exhausted ({searches}/{self.daily_search_limit} searches, "
                    f"{rows}/{self.daily_row_limit} rows). Cached results remain available for "
                    f"{self.cache_ttl_seconds // 60} minutes."
                )
            db.execute(
                """INSERT INTO vast_offer_search_budget(day,searches,rows) VALUES(?,?,?)
                   ON CONFLICT(day) DO UPDATE SET searches=excluded.searches,rows=excluded.rows""",
                (today, searches + 1, rows + limit),
            )
            db.commit()

        client = VastClient(
            api_key=settings.vast_api_key.get_secret_value(),
            base_url=settings.vast_api_base_url,
        )
        try:
            offers = await client.search_offers(limit=limit)
        except Exception:
            # Release the reservation if the provider request failed.
            with self._connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    """UPDATE vast_offer_search_budget
                       SET searches=MAX(0,searches-1), rows=MAX(0,rows-?)
                       WHERE day=?""",
                    (limit, today),
                )
                db.commit()
            raise

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO vast_offer_search_cache(cache_key,offers_json,fetched_at)
                   VALUES(?,?,?) ON CONFLICT(cache_key) DO UPDATE SET
                   offers_json=excluded.offers_json,fetched_at=excluded.fetched_at""",
                (cache_key, json.dumps([offer.model_dump() for offer in offers]), datetime.now(timezone.utc).isoformat()),
            )
            db.commit()
        return offers

    def usage(self) -> dict[str, int | str]:
        today = datetime.now(timezone.utc).date().isoformat()
        with self._connect() as db:
            row = db.execute(
                "SELECT searches,rows FROM vast_offer_search_budget WHERE day=?", (today,)
            ).fetchone()
        searches = int(row["searches"]) if row else 0
        rows = int(row["rows"]) if row else 0
        return {
            "date_utc": today,
            "searches_used": searches,
            "searches_limit": self.daily_search_limit,
            "rows_reserved": rows,
            "rows_limit": self.daily_row_limit,
            "cache_ttl_seconds": self.cache_ttl_seconds,
        }


async def search_vast_offers(settings: Settings, *, limit: int = 100) -> list[GpuOffer]:
    manager = OfferSearchManager(
        settings.vast_search_database_path,
        daily_search_limit=settings.vast_search_daily_limit,
        daily_row_limit=settings.vast_search_daily_row_limit,
        cache_ttl_seconds=settings.vast_search_cache_ttl_seconds,
    )
    return await manager.search(settings, limit=limit)
