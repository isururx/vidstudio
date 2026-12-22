import pytest

from app.config import Settings
from app.gpu.offer_search import OfferSearchLimitError, OfferSearchManager
from app.gpu.schemas import GpuOffer


@pytest.mark.asyncio
async def test_offer_search_caches_results_without_spending_more_quota(tmp_path, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def search_offers(self, *, limit):
            calls.append(limit)
            return [GpuOffer(
                offer_id=1, gpu_name="Test GPU", gpu_vram_gb=32,
                system_ram_gb=64, disk_gb=200, dph_total=0.2,
            )]

    monkeypatch.setattr("app.gpu.offer_search.VastClient", FakeClient)
    settings = Settings(vast_api_key="test")
    manager = OfferSearchManager(tmp_path / "quota.sqlite3", daily_search_limit=2, daily_row_limit=200)

    first = await manager.search(settings, limit=100)
    second = await manager.search(settings, limit=100)

    assert first[0].offer_id == second[0].offer_id == 1
    assert calls == [100]


@pytest.mark.asyncio
async def test_offer_search_caps_limit_at_100_and_enforces_daily_budget(tmp_path, monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def search_offers(self, *, limit):
            calls.append(limit)
            return []

    monkeypatch.setattr("app.gpu.offer_search.VastClient", FakeClient)
    settings = Settings(vast_api_key="test")
    manager = OfferSearchManager(
        tmp_path / "quota.sqlite3", daily_search_limit=2,
        daily_row_limit=200, cache_ttl_seconds=60,
    )

    await manager.search(settings, limit=500)
    # Force cache expiry so the next request must use the API.
    with manager._connect() as db:
        db.execute(
            "UPDATE vast_offer_search_cache SET fetched_at='2000-01-01T00:00:00+00:00'"
        )
    await manager.search(settings, limit=500)

    with pytest.raises(OfferSearchLimitError):
        with manager._connect() as db:
            db.execute(
                "UPDATE vast_offer_search_cache SET fetched_at='2000-01-01T00:00:00+00:00'"
            )
        await manager.search(settings, limit=500)

    assert calls == [100, 100]
