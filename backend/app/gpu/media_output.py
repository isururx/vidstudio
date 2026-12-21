"""ComfyUI media output discovery and safe download helpers."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx


class ComfyUIError(RuntimeError):
    """Raised when ComfyUI media cannot be retrieved safely."""


ALLOWED_MEDIA_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".gif"}


def extract_media_outputs(outputs: dict[str, Any]) -> list[dict[str, str]]:
    """Collect ComfyUI image/video/gif descriptors without inventing filenames."""
    found: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    if not isinstance(outputs, dict):
        raise ComfyUIError("ComfyUI outputs must be an object.")

    for node_output in outputs.values():
        if not isinstance(node_output, dict):
            continue
        for kind in ("videos", "gifs", "images"):
            items = node_output.get(kind, [])
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                filename = item.get("filename")
                if not isinstance(filename, str) or not filename.strip():
                    continue
                subfolder = item.get("subfolder") or ""
                output_type = item.get("type") or "output"
                if not isinstance(subfolder, str) or not isinstance(output_type, str):
                    continue
                descriptor = (filename, subfolder, output_type)
                if descriptor not in seen:
                    seen.add(descriptor)
                    found.append({
                        "filename": filename,
                        "subfolder": subfolder,
                        "type": output_type,
                        "kind": kind,
                    })
    return found


class ComfyUIMediaDownloader:
    """Stream ComfyUI /view media to disk with path and size safeguards."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 300,
        max_bytes: int = 2 * 1024 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_bytes = max_bytes
        self.transport = transport

    async def download(self, descriptor: dict[str, str], output_dir: str | Path) -> Path:
        filename = descriptor.get("filename", "")
        suffix = Path(filename).suffix.lower()
        if not filename or Path(filename).name != filename or suffix not in ALLOWED_MEDIA_SUFFIXES:
            raise ComfyUIError("ComfyUI returned an unsafe or unsupported media filename.")
        subfolder = descriptor.get("subfolder", "")
        if Path(subfolder).is_absolute() or ".." in Path(subfolder).parts:
            raise ComfyUIError("ComfyUI returned an unsafe output subfolder.")
        output = Path(output_dir).expanduser().resolve()
        output.mkdir(parents=True, exist_ok=True)
        destination = output / filename
        params = {
            "filename": filename,
            "subfolder": subfolder,
            "type": descriptor.get("type") or "output",
        }
        temporary = destination.with_name(destination.name + ".part")
        total = 0
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, transport=self.transport
            ) as client:
                async with client.stream("GET", f"{self.base_url}/view", params=params) as response:
                    response.raise_for_status()
                    declared = response.headers.get("content-length")
                    if declared and int(declared) > self.max_bytes:
                        raise ComfyUIError("ComfyUI media exceeds the configured download limit.")
                    with temporary.open("wb") as handle:
                        async for chunk in response.aiter_bytes():
                            total += len(chunk)
                            if total > self.max_bytes:
                                raise ComfyUIError("ComfyUI media exceeds the configured download limit.")
                            handle.write(chunk)
            if total == 0:
                raise ComfyUIError("ComfyUI returned an empty media file.")
            temporary.replace(destination)
            return destination
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            if isinstance(exc, ComfyUIError):
                raise
            raise ComfyUIError(f"Could not download ComfyUI media {filename}: {exc}") from exc


async def upload_media_to_r2(
    *, file_path: str | Path, page_id: str, job_id: str,
    account_id: str, access_key_id: str, secret_access_key: str, bucket: str,
) -> dict[str, Any]:
    """Run the existing synchronous, checksum-verifying R2 upload off the event loop."""
    from app.gpu.r2_storage import upload_file_to_r2

    return await asyncio.to_thread(
        upload_file_to_r2,
        file_path=file_path,
        page_id=page_id,
        job_id=job_id,
        account_id=account_id,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        bucket=bucket,
    )


async def execute_workflow_and_download(
    *,
    comfyui_client: Any,
    workflow: dict[str, Any],
    output_dir: str | Path,
    download_max_bytes: int = 2 * 1024 * 1024 * 1024,
    downloader: ComfyUIMediaDownloader | None = None,
) -> list[Path]:
    """Submit a workflow, wait for success, then download all generated video/gif files."""
    prompt_id = await comfyui_client.submit_workflow(workflow)
    completed = await comfyui_client.wait_for_completion(prompt_id)
    descriptors = [
        item for item in extract_media_outputs(completed.get("outputs", {}))
        if item["kind"] in {"videos", "gifs"}
    ]
    if not descriptors:
        raise ComfyUIError(f"Workflow {prompt_id} completed without video or GIF outputs.")

    downloader = downloader or ComfyUIMediaDownloader(
        comfyui_client.base_url, max_bytes=download_max_bytes
    )
    paths: list[Path] = []
    for descriptor in descriptors:
        paths.append(await downloader.download(descriptor, output_dir))
    return paths
