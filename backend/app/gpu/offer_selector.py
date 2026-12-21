from app.gpu.schemas import CandidateTier, GpuOffer, RankedOffer


def classify_offer(offer: GpuOffer, *, min_vram_gb: int = 32, min_system_ram_gb: int = 32, min_disk_gb: int = 150, max_hourly_rate_usd: float = 0.50, benchmark_approved: bool = False) -> RankedOffer:
    reasons: list[str] = []
    tier = CandidateTier.EXPERIMENTAL
    if offer.gpu_vram_gb < 12:
        tier = CandidateTier.REJECTED
        reasons.append('Below minimum experimental screening threshold (12 GB VRAM).')
    elif offer.gpu_vram_gb >= min_vram_gb:
        tier = CandidateTier.PRODUCTION_SCREENING
        reasons.append(f'Meets initial {min_vram_gb} GB VRAM screening target.')
    else:
        reasons.append(f'Experimental only: {offer.gpu_vram_gb:g} GB VRAM is below {min_vram_gb} GB screening target.')
    if offer.system_ram_gb < min_system_ram_gb:
        reasons.append(f'System RAM below {min_system_ram_gb} GB target.')
        if tier == CandidateTier.PRODUCTION_SCREENING:
            tier = CandidateTier.EXPERIMENTAL
    if offer.disk_gb < min_disk_gb:
        reasons.append(f'Disk below {min_disk_gb} GB target.')
        if tier == CandidateTier.PRODUCTION_SCREENING:
            tier = CandidateTier.EXPERIMENTAL
    if offer.dph_total > max_hourly_rate_usd:
        reasons.append(f'Hourly cost exceeds configured ceiling (${max_hourly_rate_usd:.3f}/hour).')
        if tier == CandidateTier.PRODUCTION_SCREENING:
            tier = CandidateTier.EXPERIMENTAL
    if benchmark_approved:
        reasons.append('A matching LTX-2.5 benchmark approval was supplied.')
    else:
        reasons.append('No matching LTX-2.5 benchmark approval; not production-approved.')
    eligible = tier == CandidateTier.PRODUCTION_SCREENING and benchmark_approved
    if eligible:
        reasons.append('Passed screening and has matching benchmark approval.')
    else:
        reasons.append('Not eligible for automatic production selection.')
    return RankedOffer(offer=offer, tier=tier, eligible_for_production=eligible, reasons=reasons, estimated_hourly_cost_usd=offer.dph_total, benchmark_status='approved' if benchmark_approved else 'not_tested')


def rank_offers(offers: list[GpuOffer], **criteria) -> list[RankedOffer]:
    ranked = [classify_offer(offer, **criteria) for offer in offers]
    return sorted(ranked, key=lambda item: (not item.eligible_for_production, item.estimated_hourly_cost_usd, -item.offer.gpu_vram_gb))
