"""Select production-capable Vast.ai offers for the LTX-2.5 profile."""
from app.gpu.schemas import GpuOffer


MIN_VRAM_GB = 32.0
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
    """Return only offers meeting the user's LTX-2.5 capability requirements.

    Price is used to rank qualifying offers, not as an artificial hourly cap.
    """
    eligible = [
        offer for offer in offers
        if offer.gpu_vram_gb >= MIN_VRAM_GB
        and offer.system_ram_gb >= max(MIN_SYSTEM_RAM_GB, float(min_system_ram_gb))
        and offer.disk_gb >= max(MIN_DISK_GB, float(min_disk_gb))
        and (offer.reliability is None or offer.reliability >= MIN_RELIABILITY)
        and (offer.cuda_max_good is None or offer.cuda_max_good >= MIN_CUDA_VERSION)
    ]
    eligible.sort(
        key=lambda offer: (
            offer.dph_total,
            -(offer.gpu_vram_gb >= 48),
            -float(offer.reliability or 0),
        )
    )
    return {"LTX-2.5 compatible GPUs · 32 GB+ VRAM": eligible[:max(1, per_category)]}
