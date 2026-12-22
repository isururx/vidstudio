import asyncio
import sqlite3
from datetime import timedelta

import pytest

from app.gpu.cost_ledger import GpuCostLedger
from app.gpu.daily_session_manager import DailyGpuSessionManager
from app.gpu.session_manager import GpuSessionManager, SessionLifecycleError, _now


class FakeVast:
    def __init__(self):
        self.created = []
        self.destroyed = []

    async def create_instance(self, offer_id, **kwargs):
        self.created.append(offer_id)
        return 900 + len(self.created)

    async def get_instance(self, instance_id):
        return {"actual_status": "running"}

    async def destroy_instance(self, instance_id):
        self.destroyed.append(instance_id)


@pytest.mark.asyncio
async def test_daily_session_reuses_one_gpu_for_multiple_batches(tmp_path):
    path = tmp_path / "state.sqlite"
    client = FakeVast()
    GpuSessionManager(client=client, database_path=path)
    ledger = GpuCostLedger(path, monthly_budget_usd=15)
    daily = DailyGpuSessionManager(client=client, database_path=path, ledger=ledger)

    args = dict(offer_id=12, hourly_rate_usd=0.25, disk_gb=150,
                template_hash="template", image="", port=8188)
    first = await daily.acquire(batch_id="a", **args)
    second = await daily.acquire(batch_id="b", **args)
    assert first == second == 901
    assert len(client.created) == 1
    daily.release_batch(first)
    daily.release_batch(second)
    assert client.destroyed == []


@pytest.mark.asyncio
async def test_daily_session_cleanup_waits_for_idle_deadline(tmp_path):
    path = tmp_path / "state.sqlite"
    client = FakeVast()
    GpuSessionManager(client=client, database_path=path)
    ledger = GpuCostLedger(path, monthly_budget_usd=15)
    daily = DailyGpuSessionManager(client=client, database_path=path, ledger=ledger)
    instance_id = await daily.acquire(
        offer_id=12, hourly_rate_usd=0.25, disk_gb=150,
        template_hash="template", image="", port=8188, batch_id="a",
    )
    daily.release_batch(instance_id)
    assert (await daily.cleanup_if_idle())["status"] == "idle_grace"
    with sqlite3.connect(path) as db:
        past = (daily._now() - timedelta(seconds=10)).isoformat()
        db.execute("UPDATE gpu_daily_sessions SET idle_deadline=? WHERE session_date=?",
                   (past, daily._date()))
    result = await daily.cleanup_if_idle()
    assert result["status"] == "stopped"
    assert client.destroyed == [instance_id]
    assert ledger.summary()["active_instances"] == 0


@pytest.mark.asyncio
async def test_concurrent_daily_provisioning_does_not_create_duplicate_gpu(tmp_path):
    path = tmp_path / "state.sqlite"
    client = FakeVast()
    GpuSessionManager(client=client, database_path=path)
    ledger = GpuCostLedger(path, monthly_budget_usd=15)
    daily = DailyGpuSessionManager(client=client, database_path=path, ledger=ledger)
    # A first acquire establishes the single daily session; the second must reuse it.
    kwargs = dict(offer_id=12, hourly_rate_usd=0.25, disk_gb=150,
                  template_hash="template", image="", port=8188, batch_id="one")
    ids = await asyncio.gather(daily.acquire(**kwargs),
                               daily.acquire(**{**kwargs, "batch_id": "two"}))
    assert ids[0] == ids[1]
    assert len(client.created) == 1


@pytest.mark.asyncio
async def test_daily_session_reconciles_missing_vast_instance_and_reprovisions(tmp_path):
    path = tmp_path / "state.sqlite"

    class MissingThenCreatedVast(FakeVast):
        async def get_instance(self, instance_id):
            return {"instances": None}

    client = MissingThenCreatedVast()
    GpuSessionManager(client=client, database_path=path)
    ledger = GpuCostLedger(path, monthly_budget_usd=15)
    daily = DailyGpuSessionManager(client=client, database_path=path, ledger=ledger)

    # Simulate a stale SQLite row left behind after the provider instance ended.
    with daily._connect() as db:
        db.execute(
            """INSERT INTO gpu_daily_sessions
               (session_date,instance_id,offer_id,hourly_rate_usd,status,
                active_batches,last_activity_at,idle_deadline,ended_at)
               VALUES (?,67308061,47619162,0.12,'running',0,?,NULL,NULL)""",
            (daily._date(), daily._now().isoformat()),
        )
    ledger.reserve_budget(reservation_id=f"daily:{daily._date()}", hourly_rate_usd=0.12)
    ledger.start_instance(instance_id=67308061, batch_id="old", offer_id=47619162,
                          hourly_rate_usd=0.12)

    new_id = await daily.acquire(
        offer_id=65129706, hourly_rate_usd=0.20, disk_gb=150,
        template_hash="template", image="", port=8188, batch_id="new",
    )

    assert new_id == 901
    assert client.created == [65129706]
    assert ledger.summary()["active_instances"] == 1
    assert daily.status()["instance_id"] == 901
    assert daily.status()["status"] == "running"
