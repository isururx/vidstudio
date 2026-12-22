from datetime import datetime, timedelta, timezone

import pytest

from app.gpu.cost_ledger import BudgetExceeded, GpuCostLedger
from app.gpu.offer_selection import GpuOfferSelection, GpuSelectionError
from app.gpu.schemas import GpuOffer


def offer(offer_id: int, price: float = 0.2):
    return GpuOffer(
        offer_id=offer_id, gpu_name="RTX Test", gpu_vram_gb=48,
        system_ram_gb=64, disk_gb=200, dph_total=price,
    )


def test_user_can_choose_an_available_offer(tmp_path):
    service = GpuOfferSelection(tmp_path / "state.sqlite")
    session = service.create([offer(1), offer(2)], recommended_offer_id=1)
    result = service.choose(session["selection_id"], 2)
    assert result["status"] == "user_selected"
    assert result["selected_offer_id"] == 2


def test_expired_selection_automatically_chooses_recommendation(tmp_path):
    service = GpuOfferSelection(tmp_path / "state.sqlite", timeout_seconds=0)
    session = service.create([offer(1), offer(2)], recommended_offer_id=2)
    result = service.get(session["selection_id"])
    assert result["status"] == "auto_selected"
    assert result["selected_offer_id"] == 2


def test_cannot_choose_offer_outside_selection(tmp_path):
    service = GpuOfferSelection(tmp_path / "state.sqlite")
    session = service.create([offer(1)], recommended_offer_id=1)
    with pytest.raises(GpuSelectionError):
        service.choose(session["selection_id"], 999)


def test_budget_reservation_is_atomic_and_released(tmp_path):
    ledger = GpuCostLedger(tmp_path / "costs.sqlite", monthly_budget_usd=15)
    reserved = ledger.reserve_budget(reservation_id="daily:2026-12-22", hourly_rate_usd=0.3)
    assert reserved == 15
    with pytest.raises(BudgetExceeded):
        ledger.reserve_budget(reservation_id="other-session", hourly_rate_usd=0.3)
    ledger.release_reservation("daily:2026-12-22")
    assert ledger.summary()["reserved_usd"] == 0
