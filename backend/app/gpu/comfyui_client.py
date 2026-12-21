"""HTTP client for ComfyUI running on a rented Vast.ai instance."""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx


class ComfyUIError(RuntimeError):
    """Raised when ComfyUI cannot be reached or a workflow fails."""


def comfyui_base_url(instance: dict[str, Any], internal_port: int = 8188) -> str:
    """Resolve the public host port from a Vast.ai instance port mapping."""
    public_ip = instance.get("public_ipaddr") or instance.get("ip")
    ports = instance.get("ports") or {}
    entries = ports.get(f"{internal_port}/tcp") or ports.get(str(internal_port)) or []
    if isinstance(entries, dict):
        entries = [entries]
    host_port = None
    if entries and isinstance(entries[0], dict):
        host_port = entries[0].get("HostPort") or entries[0].get("host_port")
    if not public_ip or not host_port:
        raise ComfyUIError(
            f"Vast instance has no public mapping for ComfyUI port {internal_port}."
        )
    return f"http://{public_ip}:{host_port}"


class ComfyUIClient:
    """Small async client for ComfyUI's standard HTTP API."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
        )

    async def wait_until_ready(self, *, timeout_seconds: float = 600, poll_seconds: float = 5) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        last_error = "ComfyUI did not respond"
        while time.monotonic() < deadline:
            try:
                async with self._client() as client:
                    response = await client.get(f"{self.base_url}/system_stats")
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, dict):
                    return payload
                last_error = "ComfyUI returned an unexpected system_stats payload"
            except (httpx.HTTPError, ValueError) as exc:
                last_error = str(exc)
            await asyncio.sleep(min(poll_seconds, max(0, deadline - time.monotonic())))
        raise ComfyUIError(f"ComfyUI readiness timed out: {last_error}")

    async def submit_workflow(self, workflow: dict[str, Any]) -> str:
        if not isinstance(workflow, dict) or not workflow:
            raise ValueError("workflow must be a non-empty ComfyUI API-format object")
        try:
            async with self._client() as client:
                response = await client.post(
                    f"{self.base_url}/prompt", json={"prompt": workflow}
                )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ComfyUIError(f"Could not submit ComfyUI workflow: {exc}") from exc
        prompt_id = payload.get("prompt_id") if isinstance(payload, dict) else None
        if not prompt_id:
            raise ComfyUIError(f"ComfyUI did not return a prompt_id: {payload}")
        return str(prompt_id)

    async def wait_for_completion(
        self, prompt_id: str, *, timeout_seconds: float = 3600, poll_seconds: float = 3
    ) -> dict[str, Any]:
        if not prompt_id:
            raise ValueError("prompt_id is required")
        deadline = time.monotonic() + timeout_seconds
        last_status: Any = None
        while time.monotonic() < deadline:
            try:
                async with self._client() as client:
                    response = await client.get(
                        f"{self.base_url}/history/{prompt_id}"
                    )
                response.raise_for_status()
                history = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise ComfyUIError(f"Could not read ComfyUI workflow history: {exc}") from exc

            entry = history.get(prompt_id) if isinstance(history, dict) else None
            if entry:
                status = entry.get("status") or {}
                last_status = status
                status_text = str(status.get("status_str", "")).lower() if isinstance(status, dict) else ""
                if status_text in {"error", "failed"}:
                    raise ComfyUIError(f"ComfyUI workflow {prompt_id} failed: {status}")
                if status_text == "success":
                    return {
                        "prompt_id": prompt_id,
                        "outputs": entry.get("outputs", {}),
                        "status": status,
                    }
            await asyncio.sleep(min(poll_seconds, max(0, deadline - time.monotonic())))
        raise ComfyUIError(
            f"ComfyUI workflow {prompt_id} timed out after {timeout_seconds}s; "
            f"last status: {last_status}"
        )
