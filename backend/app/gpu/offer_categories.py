"""Select production-capable Vast.ai offers for the LTX-2.5 profile."""
from app.gpu.schemas import GpuOffer


MIN_VRAM_GB = 32.0
PREFERRED_VRAM_GB = 48.0
MIN_SYSTEM_RAM_GB = 32.0
MIN_DISK_GB = 150.0
MIN_RELIABILITY = 0.98
MIN_CUDA_VERSION = 12.0


def select_offer_categories(
    offers: list[GpuOffer],
    *,
    min_system_ram_gb: int = MIN_SYSTEM_RAM_GB,
    min_disk_gb: int = MIN_DISK_GB,
    max_hourly_rate_usd: float = float("inf"),
    min_network_mbps: float = 0,
    per_category: int = 500,
) -> dict[str, list[GpuOffer]]:
    """Return only offers with known, sufficient LTX-2.5 host capabilities.

    No fixed hourly-price or network-speed ceiling is applied. Cheapest
    compatible offers rank first; 48 GB+ cards win ties.
    """
    eligible = [
        offer for offer in offers
        if offer.gpu_vram_gb >= MIN_VRAM_GB
        and offer.system_ram_gb >= max(MIN_SYSTEM_RAM_GB, float(min_system_ram_gb))
        and offer.disk_gb >= max(MIN_DISK_GB, float(min_disk_gb))
        and offer.reliability is not None
        and offer.reliability >= MIN_RELIABILITY
        and offer.cuda_max_good is not None
        and offer.cuda_max_good >= MIN_CUDA_VERSION
    ]
    eligible.sort(
        key=lambda offer: (
            offer.dph_total,
            -(offer.gpu_vram_gb >= PREFERRED_VRAM_GB),
            -float(offer.reliability or 0),
        )
    )
    return {"LTX-2.5 compatible GPUs · 32 GB+ VRAM": eligible[:max(1, per_category)]}
