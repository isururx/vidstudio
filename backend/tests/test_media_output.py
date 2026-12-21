from pathlib import Path

import httpx
import pytest

from app.gpu.media_output import (
    ComfyUIMediaDownloader,
    ComfyUIError,
    extract_media_outputs,
)


def test_extract_media_outputs_deduplicates_descriptors():
    outputs = {
        "9": {"videos": [{"filename": "clip.mp4", "subfolder": "batch", "type": "output"}]},
        "10": {"videos": [{"filename": "clip.mp4", "subfolder": "batch", "type": "output"}],
               "gifs": [{"filename": "preview.gif"}]},
    }
    found = extract_media_outputs(outputs)
    assert [item["filename"] for item in found] == ["clip.mp4", "preview.gif"]
    assert found[0]["subfolder"] == "batch"


def test_extract_media_outputs_ignores_missing_filenames():
    assert extract_media_outputs({"1": {"videos": [{"type": "output"}]}}) == []


@pytest.mark.asyncio
async def test_download_streams_view_output_to_disk(tmp_path):
    def handler(request):
        assert request.url.path == "/view"
        assert request.url.params["filename"] == "clip.mp4"
        assert request.url.params["subfolder"] == "batch"
        return httpx.Response(200, content=b"fake-video-data",
                              headers={"content-type": "video/mp4"})

    downloader = ComfyUIMediaDownloader(
        "http://comfy.test", transport=httpx.MockTransport(handler)
    )
    path = await downloader.download(
        {"filename": "clip.mp4", "subfolder": "batch", "type": "output"},
        tmp_path,
    )
    assert path.read_bytes() == b"fake-video-data"
    assert path.name == "clip.mp4"


@pytest.mark.asyncio
async def test_download_rejects_unsafe_filename(tmp_path):
    downloader = ComfyUIMediaDownloader("http://comfy.test")
    with pytest.raises(ComfyUIError, match="unsafe or unsupported"):
        await downloader.download(
            {"filename": "../clip.mp4", "subfolder": "", "type": "output"},
            tmp_path,
        )


@pytest.mark.asyncio
async def test_download_enforces_maximum_size_and_removes_partial_file(tmp_path):
    def handler(request):
        return httpx.Response(200, content=b"123456789")

    downloader = ComfyUIMediaDownloader(
        "http://comfy.test", max_bytes=5, transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ComfyUIError, match="download limit"):
        await downloader.download(
            {"filename": "clip.mp4", "subfolder": "", "type": "output"},
            tmp_path,
        )
    assert not (tmp_path / "clip.mp4").exists()
    assert not (tmp_path / "clip.mp4.part").exists()


@pytest.mark.asyncio
async def test_download_rejects_empty_response(tmp_path):
    def handler(request):
        return httpx.Response(200, content=b"")

    downloader = ComfyUIMediaDownloader(
        "http://comfy.test", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ComfyUIError, match="empty"):
        await downloader.download(
            {"filename": "clip.mp4", "subfolder": "", "type": "output"},
            tmp_path,
        )
