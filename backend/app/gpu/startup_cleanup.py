"""Destroy previously tracked VidStudio GPU instances on service startup.

Only instance IDs recorded in VidStudio's own SQLite database are considered;
unrelated Vast.ai rentals in the user's account are never touched.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from app.gpu.session_manager import _instance_is_running
from app.gpu.vast_client import VastClient


async def cleanup_previous_vidstudio_instances(
    *, client: VastClient, database_path: str | Path
) -> dict[str, Any]:
    path = Path(database_path)
    if not path.exists():
        return {"status": "no_state_database", "checked": 0, "destroyed": []}

    with sqlite3.connect(path, timeout=30) as db:
        candidates: set[int] = set()
        tables = {
            row[0]
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "gpu_daily_sessions" in tables:
            candidates.update(
                int(row[0]) for row in db.execute(
                    "SELECT DISTINCT instance_id FROM gpu_daily_sessions "
                    "WHERE instance_id IS NOT NULL AND instance_id > 0"
                ).fetchall()
            )
        if "gpu_batches" in tables:
            candidates.update(
                int(row[0]) for row in db.execute(
                    "SELECT DISTINCT instance_id FROM gpu_batches "
                    "WHERE instance_id IS NOT NULL AND instance_id > 0"
                ).fetchall()
            )
        if "gpu_provisioning" in tables:
            candidates.update(
                int(row[0]) for row in db.execute(
                    "SELECT DISTINCT instance_id FROM gpu_provisioning "
                    "WHERE instance_id IS NOT NULL AND instance_id > 0"
                ).fetchall()
            )

    destroyed: list[int] = []
    already_stopped: list[int] = []
    errors: dict[str, str] = {}
    for instance_id in sorted(candidates):
        try:
            state = await client.get_instance(instance_id)
            if not state:
                already_stopped.append(instance_id)
                continue
            if not _instance_is_running(state):
                # Never issue a destructive request unless Vast explicitly says
                # this tracked instance is running.
                already_stopped.append(instance_id)
                continue
            await client.destroy_instance(instance_id)
            destroyed.append(instance_id)
        except Exception as exc:
            errors[str(instance_id)] = str(exc)

    # Reconcile local state only for instances confirmed stopped/destroyed.
    reconciled = set(destroyed + already_stopped)
    if reconciled:
        with sqlite3.connect(path, timeout=30) as db:
            placeholders = ",".join("?" for _ in reconciled)
            ids = tuple(sorted(reconciled))
            if "gpu_daily_sessions" in tables:
                db.execute(
                    f"UPDATE gpu_daily_sessions SET status='stopped', active_batches=0, "
                    f"idle_deadline=NULL, ended_at=datetime('now') "
                    f"WHERE instance_id IN ({placeholders})",
                    ids,
                )
            if "gpu_batches" in tables:
                db.execute(
                    f"UPDATE gpu_batches SET status='stopped_on_restart', "
                    f"error='GPU instance stopped during VidStudio service startup cleanup', "
                    f"lease_owner=NULL, lease_expires_at=NULL, updated_at=datetime('now') "
                    f"WHERE instance_id IN ({placeholders}) "
                    f"AND status NOT IN ('completed','manually_stopped')",
                    ids,
                )
            if "gpu_provisioning" in tables:
                db.execute(
                    f"UPDATE gpu_provisioning SET status='failed', stage='stopped_on_restart', "
                    f"progress=100, error='GPU instance stopped during VidStudio service startup cleanup', "
                    f"updated_at=datetime('now') WHERE instance_id IN ({placeholders}) "
                    f"AND status NOT IN ('failed','stopped')",
                    ids,
                )

    return {
        "status": "completed" if not errors else "completed_with_errors",
        "checked": len(candidates),
        "destroyed": destroyed,
        "already_stopped": already_stopped,
        "errors": errors,
    }
