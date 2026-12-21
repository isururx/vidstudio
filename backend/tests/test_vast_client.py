import httpx
import pytest

from app.gpu.vast_client import VastClient


def test_normalize_offer_converts_memory_units():
    row = {
        "id": 123,
        "gpu_name": "RTX 3090",
        "gpu_ram": 24576,
        "cpu_ram": 65536,
        "disk_space": 200,
        "dph_total": 0.22,
        "reliability": 0.99,
    }
    result = VastClient._normalize_offer(row)
    assert result.offer_id == 123
    assert result.gpu_vram_gb == 24
    assert result.system_ram_gb == 64
    assert result.disk_gb == 200
    assert result.dph_total == 0.22


@pytest.mark.asyncio
async def test_search_offers_uses_post_bundles_endpoint(monkeypatch):
    captured = {}

    class FakeResponse:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {
                "offers": [
                    {
                        "id": 77,
                        "gpu_name": "RTX 3090",
                        "gpu_ram": 24576,
                        "cpu_ram": 65536,
                        "disk_space": 200,
                        "dph_total": 0.25,
                    }
                ]
            }

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            captured["url"] = url
            captured["headers"] = kwargs["headers"]
            captured["json"] = kwargs["json"]
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    client = VastClient(api_key="test-secret")
    offers = await client.search_offers(limit=25)

    assert len(offers) == 1
    assert offers[0].offer_id == 77
    assert captured["url"] == "https://console.vast.ai/api/v0/bundles/"
    assert captured["headers"]["Authorization"] == "Bearer test-secret"
    assert captured["json"]["type"] == "ondemand"
    assert captured["json"]["limit"] == 25


def test_search_offers_rejects_empty_api_key():
    with pytest.raises(ValueError, match="VAST_API_KEY"):
        VastClient(api_key="")


@pytest.mark.asyncio
async def test_create_instance_uses_offer_id_and_returns_new_contract(monkeypatch):
    captured = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"success": True, "new_contract": 9876}

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def put(self, url, **kwargs):
            captured["url"] = url
            captured["headers"] = kwargs["headers"]
            captured["json"] = kwargs["json"]
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    client = VastClient(api_key="test-secret")
    instance_id = await client.create_instance(
        1234, disk_gb=150, template_hash="template-hash", port=8188
    )

    assert instance_id == 9876
    assert captured["url"] == "https://console.vast.ai/api/v0/asks/1234"
    assert captured["json"]["template_hash_id"] == "template-hash"
    assert captured["json"]["target_state"] == "running"
    assert captured["json"]["cancel_unavail"] is True
    assert "-p 8188:8188" in captured["json"]["env"]
