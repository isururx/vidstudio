from typing import Any
import httpx
from app.gpu.schemas import GpuOffer


class VastApiError(RuntimeError):
    pass


class VastClient:
    """Read-only Vast.ai marketplace client. No instance mutation methods are exposed."""
    def __init__(self, api_key: str, base_url: str = 'https://console.vast.ai/api/v0', timeout_seconds: float = 30.0):
        if not api_key:
            raise ValueError('VAST_API_KEY is not configured.')
        self._api_key = api_key
        self._base_url = base_url.rstrip('/')
        self._timeout = timeout_seconds

    async def search_offers(self, limit: int = 100) -> list[GpuOffer]:
        payload = {'verified': {'eq': True}, 'rentable': {'eq': True}, 'disk_space': {'gte': 150}, 'gpu_ram': {'gte': 12000}, 'order': [['dph_total', 'asc']], 'limit': max(1, min(limit, 500)), 'type': 'on-demand'}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.put(f'{self._base_url}/bundles/', headers={'Authorization': f'Bearer {self._api_key}'}, json=payload)
        if response.status_code >= 400:
            raise VastApiError(f'Vast.ai offer search failed ({response.status_code}): {response.text[:500]}')
        data: Any = response.json()
        rows = data.get('offers', data) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise VastApiError('Unexpected Vast.ai offer response format.')
        return [self._normalize_offer(row) for row in rows if isinstance(row, dict)]

    @staticmethod
    def _normalize_offer(row: dict[str, Any]) -> GpuOffer:
        return GpuOffer(offer_id=int(row.get('id', row.get('ask_contract_id', 0))), gpu_name=str(row.get('gpu_name') or row.get('gpu_name_display') or 'Unknown GPU'), gpu_vram_gb=float(row.get('gpu_ram', 0) or 0) / 1024, system_ram_gb=float(row.get('cpu_ram', 0) or 0) / 1024, disk_gb=float(row.get('disk_space', 0) or 0), dph_total=float(row.get('dph_total', row.get('dph', 0)) or 0), reliability=_optional_float(row.get('reliability')), cuda_max_good=_optional_float(row.get('cuda_max_good')), inet_down_mbps=_optional_float(row.get('inet_down')), inet_up_mbps=_optional_float(row.get('inet_up')), raw={k: row.get(k) for k in ('id', 'gpu_name', 'num_gpus', 'cpu_name', 'cpu_cores', 'cpu_ram', 'gpu_ram', 'disk_space', 'dph_total', 'reliability', 'cuda_max_good', 'inet_down', 'inet_up', 'dlperf', 'machine_id') if k in row})


def _optional_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
