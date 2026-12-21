from typing import Any

import httpx

from app.gpu.schemas import GpuOffer


class VastApiError(RuntimeError):
    """Raised when Vast.ai returns an unexpected response."""


class VastClient:
    """Read-only Vast.ai marketplace client.

    This client only searches offers. It intentionally has no instance
    create, stop, or destroy methods.
    """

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

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._base_url}/bundles/",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
            )

        if response.status_code >= 400:
            detail = response.text[:500]
            if response.status_code in (401, 403):
                raise VastApiError(
                    f"Vast.ai authentication failed ({response.status_code}). "
                    "Check that VAST_API_KEY is valid and active. "
                    f"Response: {detail}"
                )
            raise VastApiError(
                f"Vast.ai offer search failed ({response.status_code}): {detail}"
            )

        try:
            data: Any = response.json()
        except ValueError as exc:
            raise VastApiError("Vast.ai returned a non-JSON response.") from exc

        rows = data.get("offers", data) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise VastApiError("Unexpected Vast.ai offer response format.")

        return [self._normalize_offer(row) for row in rows if isinstance(row, dict)]

    @staticmethod
    def _normalize_offer(row: dict[str, Any]) -> GpuOffer:
        # Vast.ai REST returns gpu_ram and cpu_ram in MB.
        return GpuOffer(
            offer_id=int(row.get("id", row.get("ask_contract_id", 0))),
            gpu_name=str(
                row.get("gpu_name") or row.get("gpu_name_display") or "Unknown GPU"
            ),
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
