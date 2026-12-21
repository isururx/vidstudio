from app.gpu.offer_selector import classify_offer, rank_offers
from app.gpu.schemas import CandidateTier, GpuOffer


def make_offer(offer_id, name, vram, hourly, ram=64, disk=200):
    return GpuOffer(offer_id=offer_id, gpu_name=name, gpu_vram_gb=vram, system_ram_gb=ram, disk_gb=disk, dph_total=hourly)


def test_24gb_4090_is_experimental_without_benchmark():
    result = classify_offer(make_offer(1, 'RTX 4090', 24, 0.25))
    assert result.tier == CandidateTier.EXPERIMENTAL
    assert not result.eligible_for_production


def test_48gb_a40_requires_benchmark_approval():
    result = classify_offer(make_offer(2, 'A40', 48, 0.40))
    assert result.tier == CandidateTier.PRODUCTION_SCREENING
    assert not result.eligible_for_production


def test_benchmark_approved_48gb_offer_is_eligible():
    result = classify_offer(make_offer(3, 'A40', 48, 0.35), benchmark_approved=True)
    assert result.eligible_for_production


def test_insufficient_system_ram_demotes_offer():
    result = classify_offer(make_offer(4, 'A40', 48, 0.35, ram=16))
    assert result.tier == CandidateTier.EXPERIMENTAL


def test_hourly_ceiling_demotes_offer():
    result = classify_offer(make_offer(5, 'A40', 48, 0.90), max_hourly_rate_usd=0.50)
    assert result.tier == CandidateTier.EXPERIMENTAL


def test_low_vram_is_rejected():
    result = classify_offer(make_offer(6, 'RTX 4060', 8, 0.10))
    assert result.tier == CandidateTier.REJECTED


def test_sorting_prefers_cheapest_when_nothing_benchmarked():
    items = rank_offers([make_offer(1, 'A40', 48, 0.45), make_offer(2, 'RTX 4090', 24, 0.20), make_offer(3, 'RTX A6000', 48, 0.40)])
    assert all(not item.eligible_for_production for item in items)
    assert items[0].offer.offer_id == 2
