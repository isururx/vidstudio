"""Group eligible Vast.ai offers into the 16 GB and 24 GB VRAM choices."""
from app.gpu.schemas import GpuOffer

CATEGORY_RANGES = {
    "16 GB VRAM": (14.0, 20.0),
    "24 GB VRAM": (22.0, 28.0),
}


def select_offer_categories(offers: list[GpuOffer], *, min_system_ram_gb: int = 32,
                            min_disk_gb: int = 150, max_hourly_rate_usd: float = 0.50,
                            min_network_mbps: float = 600, per_category: int = 10) -> dict[str, list[GpuOffer]]:
    """Return up to ten lowest-cost offers per VRAM category after hard filters."""
    result: dict[str, list[GpuOffer]] = {}
    for label, (lower, upper) in CATEGORY_RANGES.items():
        eligible = [
            offer for offer in offers
            if lower <= offer.gpu_vram_gb < upper
            and offer.system_ram_gb >= min_system_ram_gb
            and offer.disk_gb >= min_disk_gb
            and offer.dph_total <= max_hourly_rate_usd
            and (offer.inet_down_mbps or 0) >= min_network_mbps
            and (offer.inet_up_mbps or 0) >= min_network_mbps
        ]
        result[label] = sorted(
            eligible, key=lambda offer: (offer.dph_total, -float(offer.reliability or 0))
        )[:per_category]
    return result
