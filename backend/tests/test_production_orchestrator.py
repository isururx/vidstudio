from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.gpu.production_orchestrator import (
    GpuProductionOrchestrator,
    ProductionOrchestratorError,
)
from app.gpu.schemas import GpuOffer
from app.gpu.session_manager import BatchJob


def settings(**overrides):
    values = {
        "vast_api_key": SecretStr("test-key"),
        "gpu_template_hash": "template",
        "min_production_vram_gb": 16,
        "min_system_ram_gb": 32,
        "gpu_hourly_rate_cap_usd": 0.50,
        "r2_account_id": "account",
        "r2_access_key_id": SecretStr("access"),
        "r2_secret_access_key": SecretStr("secret"),
        "r2_bucket": "videos",
    }
    values.update(overrides)
    return Settings(**values)


class FakeVast:
    def __init__(self, offer_rate=0.25):
        self.offer_rate = offer_rate
        self.searched = 0

    async def search_offers(self, limit=100):
        self.searched += 1
        return [GpuOffer(
            offer_id=77, gpu_name="Test GPU", gpu_vram_gb=24,
            system_ram_gb=64, disk_gb=200, dph_total=self.offer_rate,
        )]


class FakeManager:
    def __init__(self, existing=None):
        self.kwargs = None
        self.existing = existing

    def get_batch(self, batch_id):
        return self.existing

    async def run_batch(self, **kwargs):
        self.kwargs = kwargs
        return {"status": "completed"}


@pytest.mark.asyncio
async def test_orchestrator_wires_runner_and_verified_r2_uploader(monkeypatch, tmp_path):
    import app.gpu.production_orchestrator as module

    async def fake_execute(**kwargs):
        assert kwargs["workflow"] == {"1": {"class_type": "SaveVideo"}}
        output = Path(kwargs["output_dir"]) / "clip.mp4"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"video")
        return [output]

    async def fake_upload(**kwargs):
        assert kwargs["page_id"] == "science"
        assert kwargs["job_id"] == "job-1"
        return {"verified": True, "key": "reels/science/job-1/clip.mp4"}

    class FakeComfyClient:
        def __init__(self, base_url, timeout_seconds):
            self.base_url = base_url

        async def wait_until_ready(self, **kwargs):
            return {"ready": True}

    monkeypatch.setattr(module, "ComfyUIClient", FakeComfyClient)
    monkeypatch.setattr(module, "execute_workflow_and_download", fake_execute)
    monkeypatch.setattr(module, "upload_media_to_r2", fake_upload)

    class FakeVastWithInstance(FakeVast):
        async def get_instance(self, instance_id):
            return {
                "public_ipaddr": "203.0.113.1",
                "ports": {"8188/tcp": [{"HostPort": "30000"}]},
            }

    vast = FakeVastWithInstance()
    manager = FakeManager()
    orchestrator = GpuProductionOrchestrator(
        settings=settings(), vast_client=vast, session_manager=manager,
        output_root=tmp_path,
    )
    result = await orchestrator.run_batch(
        batch_id="batch-1", offer_id=77,
        jobs=[BatchJob("job-1", "science", {
            "workflow": {"1": {"class_type": "SaveVideo"}}
        })],
    )
    assert result["status"] == "completed"
    assert manager.kwargs["port"] == 8188
    assert manager.kwargs["verified_uploader"] is not None
    assert vast.searched == 1

    paths = await manager.kwargs["runner"](
        456, BatchJob("job-1", "science", {
            "workflow": {"1": {"class_type": "SaveVideo"}}
        })
    )
    assert paths[0].exists()
    uploaded = await manager.kwargs["verified_uploader"](
        BatchJob("job-1", "science", {}), paths[0]
    )
    assert uploaded["verified"] is True


@pytest.mark.asyncio
async def test_orchestrator_rejects_offer_above_hourly_cap(tmp_path):
    vast = FakeVast(offer_rate=0.75)
    manager = FakeManager()
    orchestrator = GpuProductionOrchestrator(
        settings=settings(), vast_client=vast, session_manager=manager,
        output_root=tmp_path,
    )
    with pytest.raises(ProductionOrchestratorError, match="hourly rate cap"):
        await orchestrator.run_batch(
            batch_id="batch-2", offer_id=77,
            jobs=[BatchJob("job-2", "science", {"workflow": {"1": {}}})],
        )
    assert manager.kwargs is None


@pytest.mark.asyncio
async def test_orchestrator_rejects_unconfigured_r2_before_offer_search(tmp_path):
    vast = FakeVast()
    manager = FakeManager()
    orchestrator = GpuProductionOrchestrator(
        settings=settings(r2_bucket=""), vast_client=vast,
        session_manager=manager, output_root=tmp_path,
    )
    with pytest.raises(ProductionOrchestratorError, match="R2"):
        await orchestrator.run_batch(
            batch_id="batch-3", offer_id=77,
            jobs=[BatchJob("job-3", "science", {"workflow": {"1": {}}})],
        )
    assert vast.searched == 0


@pytest.mark.asyncio
async def test_existing_batch_skips_current_offer_discovery(tmp_path):
    # Recovery must use the persisted original instance even if its offer is
    # no longer listed in the live market search response.
    class EmptyOfferVast(FakeVast):
        async def search_offers(self, limit=100):
            self.searched += 1
            return []

    vast = EmptyOfferVast()
    manager = FakeManager(existing={"batch_id": "batch-old", "status": "failed_retryable"})
    orchestrator = GpuProductionOrchestrator(
        settings=settings(), vast_client=vast, session_manager=manager,
        output_root=tmp_path,
    )
    result = await orchestrator.run_batch(
        batch_id="batch-old", offer_id=77,
        jobs=[BatchJob("job-old", "science", {"workflow": {"1": {"class_type": "SaveVideo"}}})],
    )
    assert result["status"] == "completed"
    assert vast.searched == 0
