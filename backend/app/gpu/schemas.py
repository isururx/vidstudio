from enum import Enum
from pydantic import BaseModel, Field


class CandidateTier(str, Enum):
    PRODUCTION_SCREENING = 'production_screening'
    EXPERIMENTAL = 'experimental'
    REJECTED = 'rejected'


class GpuOffer(BaseModel):
    offer_id: int
    gpu_name: str
    gpu_vram_gb: float = Field(ge=0)
    system_ram_gb: float = Field(default=0, ge=0)
    disk_gb: float = Field(default=0, ge=0)
    dph_total: float = Field(ge=0)
    reliability: float | None = None
    cuda_max_good: float | None = None
    inet_down_mbps: float | None = None
    inet_up_mbps: float | None = None
    raw: dict = Field(default_factory=dict)


class RankedOffer(BaseModel):
    offer: GpuOffer
    tier: CandidateTier
    eligible_for_production: bool
    reasons: list[str]
    estimated_hourly_cost_usd: float
    benchmark_status: str = 'not_tested'


class OfferSearchResponse(BaseModel):
    count: int
    offers: list[RankedOffer]
    rental_actions_enabled: bool = False
