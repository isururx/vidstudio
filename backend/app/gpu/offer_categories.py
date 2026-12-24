"""Group every rentable offer into broad VRAM buckets without app-side eligibility caps."""
from app.gpu.schemas import GpuOffer


def select_offer_categories(offers: list[GpuOffer], *, min_system_ram_gb: int = 0,
                            min_disk_gb: int = 0, max_hourly_rate_usd: float = float("inf"),
                            min_network_mbps: float = 0, per_category: int = 500) -> dict[str, list[GpuOffer]]:
    """Return all discovered offers without app-side hardware, price or network caps."""
    lower_vram = [offer for offer in offers if offer.gpu_vram_gb < 20]
    higher_vram = [offer for offer in offers if offer.gpu_vram_gb >= 20]
    key = lambda offer: (offer.dph_total, -float(offer.gpu_vram_gb or 0))
    return {
        "Below 20 GB VRAM": sorted(lower_vram, key=key)[:per_category],
        "20 GB+ VRAM": sorted(higher_vram, key=key)[:per_category],
    }
