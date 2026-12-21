import hmac
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.gpu.schemas import OfferSearchResponse
from app.gpu.service import discover_ranked_offers
from app.gpu.transfer_service import TransferError, receive_output_stream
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


@app.put('/api/transfers/{job_id}/{filename}')
async def receive_gpu_output(job_id: str, filename: str, request: Request):
    """Receive one generated file from a GPU instance over Tailscale."""
    configured_token = settings.transfer_token.get_secret_value()
    supplied_token = request.headers.get('x-vidstudio-transfer-token', '')
    if not configured_token:
        raise HTTPException(status_code=503, detail='Output transfer is not configured.')
    if not hmac.compare_digest(supplied_token, configured_token):
        raise HTTPException(status_code=401, detail='Invalid transfer credentials.')

    declared_length = request.headers.get('content-length')
    max_bytes = settings.transfer_max_file_mb * 1024 * 1024
    if declared_length:
        try:
            if int(declared_length) > max_bytes:
                raise HTTPException(status_code=413, detail='Output exceeds configured file-size limit.')
        except ValueError:
            raise HTTPException(status_code=400, detail='Invalid Content-Length header.')

    try:
        result = await receive_output_stream(
            job_id=job_id,
            filename=filename,
            chunks=request.stream(),
            output_dir=Path(settings.transfer_output_dir),
            max_bytes=max_bytes,
        )
    except TransferError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result
