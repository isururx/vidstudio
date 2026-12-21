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


@pytest.mark.asyncio
async def test_execute_workflow_downloads_every_video_output(tmp_path):
    from app.gpu.media_output import execute_workflow_and_download

    class FakeComfy:
        base_url = "http://comfy.test"

        async def submit_workflow(self, workflow):
            assert workflow == {"1": {"class_type": "SaveVideo"}}
            return "prompt-1"

        async def wait_for_completion(self, prompt_id):
            assert prompt_id == "prompt-1"
            return {"outputs": {"9": {"videos": [
                {"filename": "a.mp4"}, {"filename": "b.webm"}
            ]}}}

    class FakeDownloader:
        def __init__(self):
            self.names = []

        async def download(self, descriptor, output_dir):
            self.names.append(descriptor["filename"])
            path = Path(output_dir) / descriptor["filename"]
            path.write_bytes(b"video")
            return path

    downloader = FakeDownloader()
    paths = await execute_workflow_and_download(
        comfyui_client=FakeComfy(),
        workflow={"1": {"class_type": "SaveVideo"}},
        output_dir=tmp_path,
        downloader=downloader,
    )
    assert downloader.names == ["a.mp4", "b.webm"]
    assert [path.name for path in paths] == ["a.mp4", "b.webm"]
