"""Persisted 60-second GPU offer selection with a safe automatic fallback."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.gpu.schemas import GpuOffer


class GpuSelectionError(RuntimeError):
    pass


class GpuOfferSelection:
    def __init__(self, database_path: str | Path, *, timeout_seconds: int = 60):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout_seconds = timeout_seconds
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS gpu_offer_selections (
                selection_id TEXT PRIMARY KEY,
                offers_json TEXT NOT NULL,
                recommended_offer_id INTEGER NOT NULL,
                selected_offer_id INTEGER,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                resolved_at TEXT
            )""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def create(self, offers: list[GpuOffer], *, recommended_offer_id: int) -> dict[str, Any]:
        if not offers:
            raise GpuSelectionError("No GPU offers are currently available.")
        ids = {offer.offer_id for offer in offers}
        if recommended_offer_id not in ids:
            raise GpuSelectionError("Recommended GPU offer is not in the available offer list.")
        now = datetime.now(timezone.utc)
        selection_id = uuid.uuid4().hex
        expires = now + timedelta(seconds=self.timeout_seconds)
        with self._connect() as db:
            db.execute(
                """INSERT INTO gpu_offer_selections
                   (selection_id,offers_json,recommended_offer_id,status,created_at,expires_at)
                   VALUES (?,?,?,'pending',?,?)""",
                (selection_id, json.dumps([offer.model_dump() for offer in offers]),
                 recommended_offer_id, now.isoformat(), expires.isoformat()),
            )
        return self.get(selection_id)

    def get(self, selection_id: str) -> dict[str, Any]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM gpu_offer_selections WHERE selection_id=?", (selection_id,)
            ).fetchone()
            if row is None:
                db.rollback()
                raise GpuSelectionError("GPU selection session was not found.")
            if row["status"] == "pending" and datetime.now(timezone.utc) >= datetime.fromisoformat(row["expires_at"]):
                db.execute(
                    """UPDATE gpu_offer_selections SET selected_offer_id=recommended_offer_id,
                       status='auto_selected',resolved_at=? WHERE selection_id=? AND status='pending'""",
                    (datetime.now(timezone.utc).isoformat(), selection_id),
                )
                row = db.execute(
                    "SELECT * FROM gpu_offer_selections WHERE selection_id=?", (selection_id,)
                ).fetchone()
            db.commit()
        return {
            "selection_id": row["selection_id"],
            "offers": json.loads(row["offers_json"]),
            "recommended_offer_id": row["recommended_offer_id"],
            "selected_offer_id": row["selected_offer_id"],
            "status": row["status"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
        }

    def choose(self, selection_id: str, offer_id: int) -> dict[str, Any]:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM gpu_offer_selections WHERE selection_id=?", (selection_id,)
            ).fetchone()
            if row is None:
                db.rollback()
                raise GpuSelectionError("GPU selection session was not found.")
            now = datetime.now(timezone.utc)
            if row["status"] == "pending" and now >= datetime.fromisoformat(row["expires_at"]):
                db.execute(
                    """UPDATE gpu_offer_selections SET selected_offer_id=recommended_offer_id,
                       status='auto_selected',resolved_at=? WHERE selection_id=?""",
                    (now.isoformat(), selection_id),
                )
            elif row["status"] == "pending":
                offers = json.loads(row["offers_json"])
                if offer_id not in {int(item["offer_id"]) for item in offers}:
                    db.rollback()
                    raise GpuSelectionError("Selected GPU offer is not part of this selection.")
                db.execute(
                    """UPDATE gpu_offer_selections SET selected_offer_id=?,status='user_selected',
                       resolved_at=? WHERE selection_id=? AND status='pending'""",
                    (offer_id, now.isoformat(), selection_id),
                )
            db.commit()
        return self.get(selection_id)
