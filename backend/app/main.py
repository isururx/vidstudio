from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.gpu.schemas import OfferSearchResponse
from app.gpu.service import discover_ranked_offers
from app.gpu.vast_client import VastApiError

settings = get_settings()
app = FastAPI(title='VidStudio API', version='0.2.0', description='Personal AI video studio — GPU orchestration foundation.')
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True, allow_methods=['*'], allow_headers=['*'])


@app.get('/health')
async def health():
    return {'status': 'ok', 'service': 'vidstudio-api'}


@app.get('/api/gpu/offers', response_model=OfferSearchResponse)
async def gpu_offers(limit: int = Query(default=100, ge=1, le=500)):
    try:
        offers = await discover_ranked_offers(settings, limit=limit)
    except (VastApiError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return OfferSearchResponse(count=len(offers), offers=offers)

