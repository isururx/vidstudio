from app.gpu.offer_categories import select_offer_categories
from app.gpu.schemas import GpuOffer


def offer(offer_id, vram, *, down=700, up=650, ram=64, disk=200, price=0.2):
    return GpuOffer(
        offer_id=offer_id, gpu_name=f"GPU {offer_id}", gpu_vram_gb=vram,
        system_ram_gb=ram, disk_gb=disk, dph_total=price,
        inet_down_mbps=down, inet_up_mbps=up,
    )


def test_returns_up_to_ten_per_vram_category_and_filters_network():
    offers = [
        offer(i, 16, price=0.1 + i / 1000) for i in range(1, 14)
    ] + [
        offer(i + 20, 24, price=0.1 + i / 1000) for i in range(1, 14)
    ]
    offers += [offer(99, 16, down=599), offer(100, 24, up=599)]
    result = select_offer_categories(offers)
    assert len(result["16 GB VRAM"]) == 10
    assert len(result["24 GB VRAM"]) == 10
    assert all(item.inet_down_mbps >= 600 and item.inet_up_mbps >= 600
               for group in result.values() for item in group)


def test_filters_ram_disk_and_hourly_price():
    offers = [
        offer(1, 16, ram=16),
        offer(2, 16, disk=100),
        offer(3, 16, price=0.51),
        offer(4, 24, ram=16),
    ]
    result = select_offer_categories(offers)
    assert result["16 GB VRAM"] == []
    assert result["24 GB VRAM"] == []
