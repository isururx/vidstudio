import httpx
import pytest

from app.gpu.comfyui_client import (
    ComfyUIClient,
    ComfyUIError,
    comfyui_base_url,
)


def test_resolves_vast_public_port_mapping():
    instance = {
        "public_ipaddr": "203.0.113.10",
        "ports": {"8188/tcp": [{"HostPort": "24567"}]},
    }
    assert comfyui_base_url(instance) == "http://203.0.113.10:24567"


def test_missing_port_mapping_is_rejected():
    with pytest.raises(ComfyUIError, match="no public mapping"):
        comfyui_base_url({"public_ipaddr": "203.0.113.10"})


@pytest.mark.asyncio
async def test_wait_until_ready_reads_system_stats():
    def handler(request):
        assert request.url.path == "/system_stats"
        return httpx.Response(200, json={"devices": []})

    client = ComfyUIClient(
        "http://comfy.test", transport=httpx.MockTransport(handler)
    )
    assert await client.wait_until_ready(timeout_seconds=1, poll_seconds=0) == {
        "devices": []
    }


@pytest.mark.asyncio
async def test_submit_workflow_returns_prompt_id():
    def handler(request):
        assert request.method == "POST"
        assert request.url.path == "/prompt"
        assert request.read()
        return httpx.Response(200, json={"prompt_id": "prompt-123"})

    client = ComfyUIClient(
        "http://comfy.test", transport=httpx.MockTransport(handler)
    )
    assert await client.submit_workflow({"1": {"class_type": "SaveImage"}}) == "prompt-123"


@pytest.mark.asyncio
async def test_wait_for_completion_returns_outputs():
    def handler(request):
        assert request.url.path == "/history/prompt-123"
        return httpx.Response(
            200,
            json={
                "prompt-123": {
                    "status": {"status_str": "success"},
                    "outputs": {"9": {"videos": [{"filename": "clip.mp4"}]}},
                }
            },
        )

    client = ComfyUIClient(
        "http://comfy.test", transport=httpx.MockTransport(handler)
    )
    result = await client.wait_for_completion(
        "prompt-123", timeout_seconds=1, poll_seconds=0
    )
    assert result["outputs"]["9"]["videos"][0]["filename"] == "clip.mp4"


@pytest.mark.asyncio
async def test_workflow_error_is_reported():
    def handler(request):
        return httpx.Response(
            200,
            json={"prompt-123": {"status": {"status_str": "error"}}},
        )

    client = ComfyUIClient(
        "http://comfy.test", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ComfyUIError, match="workflow prompt-123 failed"):
        await client.wait_for_completion(
            "prompt-123", timeout_seconds=1, poll_seconds=0
        )


@pytest.mark.asyncio
async def test_empty_workflow_is_rejected():
    client = ComfyUIClient("http://comfy.test")
    with pytest.raises(ValueError, match="non-empty"):
        await client.submit_workflow({})
