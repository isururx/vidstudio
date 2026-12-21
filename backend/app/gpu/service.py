from app.config import Settings
from app.gpu.offer_selector import rank_offers
from app.gpu.vast_client import VastClient


async def discover_ranked_offers(settings: Settings, *, limit: int = 100):
    client = VastClient(api_key=settings.vast_api_key.get_secret_value(), base_url=settings.vast_api_base_url)
    offers = await client.search_offers(limit=limit)
    return rank_offers(offers, min_vram_gb=settings.min_production_vram_gb, min_system_ram_gb=settings.min_system_ram_gb, min_disk_gb=settings.min_disk_gb, max_hourly_rate_usd=settings.max_gpu_hourly_rate_usd)
