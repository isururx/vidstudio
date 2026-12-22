from datetime import datetime, timezone, timedelta

import pytest

from app.gpu.cost_ledger import BudgetExceeded, GpuCostLedger


def test_ledger_counts_active_gpu_time_and_closes_it(tmp_path):
    ledger = GpuCostLedger(tmp_path / "costs.sqlite", monthly_budget_usd=15)
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    ledger.start_instance(
        instance_id=101, batch_id="batch-a", offer_id=7,
        hourly_rate_usd=0.60, started_at=start,
    )
    live = ledger.summary(now=start + timedelta(hours=2))
    assert live["spent_usd"] == 1.2
    assert live["active_instances"] == 1
    ledger.end_instance(101, ended_at=start + timedelta(hours=3))
    final = ledger.summary(now=start + timedelta(hours=4))
    assert final["spent_usd"] == 1.8
    assert final["active_instances"] == 0


def test_ledger_blocks_new_instance_when_budget_would_be_exceeded(tmp_path):
    ledger = GpuCostLedger(tmp_path / "costs.sqlite", monthly_budget_usd=0.01)
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    ledger.start_instance(
        instance_id=101, batch_id="batch-a", offer_id=7,
        hourly_rate_usd=0.60, started_at=start,
    )
    with pytest.raises(BudgetExceeded):
        ledger.start_instance(
            instance_id=102, batch_id="batch-b", offer_id=7,
            hourly_rate_usd=0.60, started_at=start + timedelta(minutes=2),
        )


def test_ledger_does_not_duplicate_recovered_instance(tmp_path):
    ledger = GpuCostLedger(tmp_path / "costs.sqlite", monthly_budget_usd=15)
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    args = dict(instance_id=101, batch_id="batch-a", offer_id=7,
                hourly_rate_usd=0.60, started_at=start)
    ledger.start_instance(**args)
    ledger.start_instance(**args)
    assert ledger.summary(now=start + timedelta(hours=1))["spent_usd"] == 0.6
