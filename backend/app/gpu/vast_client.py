from typing import Any

import httpx

from app.gpu.schemas import GpuOffer


class VastApiError(RuntimeError):
    """Raised when Vast.ai returns an unexpected response."""


class VastClient:
    """Vast.ai API client for offer discovery and controlled instance lifecycle."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://console.vast.ai/api/v0",
        timeout_seconds: float = 30.0,
    ) -> None:
        if not api_key:
            raise ValueError("VAST_API_KEY is not configured.")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                request_method = getattr(client, method.lower())
                response = await request_method(
                    f"{self._base_url}{path}", headers=self._headers(), **kwargs
                )
        except httpx.TimeoutException as exc:
            raise VastApiError(
                f"Vast.ai request timed out after {self._timeout:g} seconds ({method} {path})."
            ) from exc
        except httpx.HTTPError as exc:
            raise VastApiError(f"Vast.ai network request failed ({method} {path}): {exc}") from exc
        if response.status_code >= 400:
            detail = response.text[:500]
            if response.status_code in (401, 403):
                raise VastApiError(
                    f"Vast.ai authentication/permission failure ({response.status_code}). "
                    f"Check the API key permissions. Response: {detail}"
                )
            raise VastApiError(
                f"Vast.ai API {method} {path} failed ({response.status_code}): {detail}"
            )
        if response.status_code == 204:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise VastApiError("Vast.ai returned a non-JSON response.") from exc

    async def search_offers(self, limit: int = 100) -> list[GpuOffer]:
        """Search verified, rentable offers using Vast.ai's POST search API."""
        payload = {
            "verified": {"eq": True},
            "rentable": {"eq": True},
            "disk_space": {"gte": 150},
            "gpu_ram": {"gte": 12000},
            "order": [["dph_total", "asc"]],
            "limit": max(1, min(limit, 500)),
            "type": "ondemand",
        }
        data = await self._request("POST", "/bundles/", json=payload)
        rows = data.get("offers", data) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise VastApiError("Unexpected Vast.ai offer response format.")
        return [self._normalize_offer(row) for row in rows if isinstance(row, dict)]

    async def create_instance(
        self,
        offer_id: int,
        *,
        disk_gb: int,
        template_hash: str = "",
        image: str = "",
        port: int = 8188,
        label: str = "vidstudio-benchmark",
    ) -> int:
        """Accept an offer. The returned new_contract field is the instance ID."""
        if not template_hash and not image:
            raise ValueError("Configure BENCHMARK_TEMPLATE_HASH or BENCHMARK_IMAGE.")
        payload: dict[str, Any] = {
            "disk": disk_gb,
            "label": label,
            "runtype": "ssh",
            "target_state": "running",
            "cancel_unavail": True,
            "env": f"-p {port}:{port}",
        }
        if template_hash:
            payload["template_hash_id"] = template_hash
        else:
            payload["image"] = image
        data = await self._request("PUT", f"/asks/{offer_id}", json=payload)
        instance_id = data.get("new_contract") if isinstance(data, dict) else None
        if not instance_id:
            raise VastApiError(f"Vast.ai did not return new_contract: {data}")
        return int(instance_id)

    async def get_instance(self, instance_id: int) -> dict[str, Any]:
        data = await self._request("GET", f"/instances/{instance_id}/")
        if isinstance(data, dict):
            instance = data.get("instances", data)
            if isinstance(instance, list):
                return instance[0] if instance else {}
            if isinstance(instance, dict):
                return instance
            if instance is None:
                # Vast returns {"instances": null} when the contract no longer
                # exists. Return an empty state so lifecycle code can reconcile
                # the stale local record instead of treating it as a parser bug.
                return {}
        raise VastApiError(f"Unexpected instance response: {data}")

    async def destroy_instance(self, instance_id: int) -> None:
        """Permanently destroy an instance and its local data."""
        await self._request("DELETE", f"/instances/{instance_id}/")

    @staticmethod
    def _normalize_offer(row: dict[str, Any]) -> GpuOffer:
        # Vast.ai REST returns gpu_ram and cpu_ram in MB.
        return GpuOffer(
            offer_id=int(row.get("id", row.get("ask_contract_id", 0))),
            gpu_name=str(row.get("gpu_name") or row.get("gpu_name_display") or "Unknown GPU"),
            gpu_vram_gb=float(row.get("gpu_ram", 0) or 0) / 1024,
            system_ram_gb=float(row.get("cpu_ram", 0) or 0) / 1024,
            disk_gb=float(row.get("disk_space", 0) or 0),
            dph_total=float(row.get("dph_total", row.get("dph", 0)) or 0),
            reliability=_optional_float(row.get("reliability")),
            cuda_max_good=_optional_float(row.get("cuda_max_good")),
            inet_down_mbps=_optional_float(row.get("inet_down")),
            inet_up_mbps=_optional_float(row.get("inet_up")),
            raw={
                key: row.get(key)
                for key in (
                    "id", "gpu_name", "num_gpus", "cpu_name", "cpu_cores",
                    "cpu_ram", "gpu_ram", "disk_space", "dph_total",
                    "reliability", "cuda_max_good", "inet_down", "inet_up",
                    "dlperf", "machine_id",
                )
                if key in row
            },
        )


def _optional_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
