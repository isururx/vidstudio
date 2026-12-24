"""VidStudio's focused GPU discovery and LTX-2.5 provisioning API."""
import asyncio

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.gpu.offer_categories import select_offer_categories
from app.gpu.offer_selection import GpuOfferSelection, GpuSelectionError
from app.gpu.production_orchestrator import build_orchestrator
from app.gpu.provisioning_service import provision_and_verify
from app.gpu.provisioning_store import InstanceProvisioningStore, ProvisioningError
from app.gpu.startup_cleanup import cleanup_previous_vidstudio_instances
from app.gpu.vast_client import VastApiError
from app.gpu.offer_search import search_vast_offers

settings = get_settings()
app = FastAPI(
    title="VidStudio GPU Setup",
    version="1.0.0",
    description="Find a compatible Vast.ai GPU, rent it, and install ComfyUI with LTX-2.5.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def cleanup_previous_gpu_instances_on_api_startup():
    """Stop previous VidStudio GPU rentals before accepting new setup requests."""
    orchestrator = build_orchestrator(settings)
    result = await cleanup_previous_vidstudio_instances(
        client=orchestrator.vast_client,
        database_path=settings.gpu_session_database_path,
    )
    print(f"VidStudio startup GPU cleanup: {result}")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "vidstudio-gpu-setup"}


@app.post("/api/gpu/selections")
async def create_gpu_selection():
    """Find production-capable LTX-2.5 GPUs and open a 60-second selection."""
    try:
        offers = await search_vast_offers(settings, limit=500)
        categories = select_offer_categories(
            offers,
            min_system_ram_gb=32,
            min_disk_gb=150,
            per_category=500,
        )
        eligible = [offer for group in categories.values() for offer in group]
        if not eligible:
            raise HTTPException(
                status_code=404,
                detail=(
                    "No compatible offers found. Requirements: at least 32 GB GPU VRAM, "
                    "32 GB system RAM, 150 GB disk, reliability >= 98%, and CUDA capability >= 12."
                ),
            )
        # Cheapest compatible offer is recommended; 48 GB+ wins equal-price ties.
        recommended = min(
            eligible,
            key=lambda offer: (
                offer.dph_total,
                -(offer.gpu_vram_gb >= 48),
                -float(offer.reliability or 0),
            ),
        )
        selection = GpuOfferSelection(
            settings.gpu_session_database_path, timeout_seconds=60
        )
        result = selection.create(
            eligible, recommended_offer_id=recommended.offer_id
        )
        result["recommended_offer"] = recommended.model_dump()
        result["offer_categories"] = {
            label: [offer.model_dump() for offer in group]
            for label, group in categories.items()
        }
        return result
    except HTTPException:
        raise
    except (VastApiError, GpuSelectionError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/gpu/selections/{selection_id}")
async def get_gpu_selection(selection_id: str):
    try:
        return GpuOfferSelection(settings.gpu_session_database_path).get(selection_id)
    except GpuSelectionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/gpu/selections/{selection_id}/choose")
async def choose_gpu_offer(selection_id: str, offer_id: int):
    try:
        return GpuOfferSelection(settings.gpu_session_database_path).choose(
            selection_id, offer_id
        )
    except GpuSelectionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _run_provisioning(session_id: str, offer_id: int) -> None:
    """Run provisioning in the API process; Redis and Celery are not required."""
    orchestrator = build_orchestrator(settings)
    asyncio.run(
        provision_and_verify(
            session_id=session_id,
            offer_id=offer_id,
            settings=settings,
            client=orchestrator.vast_client,
            daily=orchestrator.daily_session_manager,
        )
    )


@app.post("/api/gpu/instances/provision")
async def start_gpu_provisioning(
    background_tasks: BackgroundTasks, selection_id: str
):
    try:
        selection = GpuOfferSelection(settings.gpu_session_database_path).get(
            selection_id
        )
        offer_id = selection.get("selected_offer_id")
        if not offer_id:
            raise HTTPException(
                status_code=409, detail="Select a GPU offer before provisioning."
            )
        selected_offer = next(
            (
                item for item in selection.get("offers", [])
                if int(item["offer_id"]) == int(offer_id)
            ),
            None,
        )
        if selected_offer is None:
            raise HTTPException(
                status_code=409,
                detail="Selected GPU offer is missing from its saved snapshot.",
            )
        store = InstanceProvisioningStore(
            settings.gpu_session_database_path, timeout_seconds=1800
        )
        session = store.create(int(offer_id), offer_snapshot=selected_offer)
        background_tasks.add_task(
            _run_provisioning, session["session_id"], int(offer_id)
        )
        return session
    except HTTPException:
        raise
    except (ProvisioningError, GpuSelectionError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/gpu/instances/provision/{session_id}")
async def gpu_provisioning_status(session_id: str):
    try:
        return InstanceProvisioningStore(
            settings.gpu_session_database_path, timeout_seconds=1800
        ).get(session_id)
    except ProvisioningError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/gpu/instances/active")
async def active_gpu_instance():
    store = InstanceProvisioningStore(
        settings.gpu_session_database_path, timeout_seconds=1800
    )
    return store.latest_ready() or {"status": "not_ready"}
