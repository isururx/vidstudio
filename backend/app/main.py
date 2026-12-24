import asyncio
import hmac
import json
from pathlib import Path

from celery.result import AsyncResult
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
from redis.exceptions import RedisError

from app.config import get_settings
from app.gpu.production_orchestrator import build_orchestrator
from app.gpu.startup_cleanup import cleanup_previous_vidstudio_instances
from app.gpu.schemas import OfferSearchResponse, GpuOffer
from app.gpu.offer_search import OfferSearchLimitError, OfferSearchManager, search_vast_offers
from app.gpu.transfer_service import TransferError, receive_output_stream
from app.gpu.vast_client import VastApiError
from app.gpu.session_manager import SessionLifecycleError
from app.gpu.cost_ledger import GpuCostLedger
from app.gpu.offer_selection import GpuOfferSelection, GpuSelectionError
from app.gpu.provisioning_store import InstanceProvisioningStore, ProvisioningError
from app.worker.provisioning_tasks import provision_gpu_instance
from app.jobs.schemas import BatchSubmitRequest, BatchSubmitResponse
from app.worker.celery_app import celery_app
from app.worker.tasks import run_gpu_batch

settings = get_settings()
app = FastAPI(title='VidStudio API', version='0.3.0', description='Personal AI video studio — GPU orchestration and job queue.')
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True, allow_methods=['*'], allow_headers=['*'])


@app.on_event('startup')
async def cleanup_previous_gpu_instances_on_api_startup():
    """Stop old VidStudio GPU rentals before accepting new API work."""
    orchestrator = build_orchestrator(settings)
    result = await cleanup_previous_vidstudio_instances(
        client=orchestrator.vast_client,
        database_path=settings.gpu_session_database_path,
    )
    print(f'VidStudio startup GPU cleanup: {result}')


@app.get('/health')
async def health():
    return {'status': 'ok', 'service': 'vidstudio-api'}


@app.get('/api/gpu/offers', response_model=OfferSearchResponse)
async def gpu_offers(limit: int = Query(default=100, ge=1, le=100)):
    try:
        offers = await search_vast_offers(settings, limit=limit)
        from app.gpu.offer_selector import rank_offers
        offers = rank_offers(offers, min_vram_gb=settings.min_production_vram_gb, min_system_ram_gb=settings.min_system_ram_gb, min_disk_gb=settings.min_disk_gb, max_hourly_rate_usd=settings.max_gpu_hourly_rate_usd)
    except OfferSearchLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except (VastApiError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return OfferSearchResponse(count=len(offers), offers=offers)



@app.get('/api/gpu/offers/budget')
async def gpu_offer_search_budget():
    manager = OfferSearchManager(
        settings.vast_search_database_path,
        daily_search_limit=settings.vast_search_daily_limit,
        daily_row_limit=settings.vast_search_daily_row_limit,
        cache_ttl_seconds=settings.vast_search_cache_ttl_seconds,
    )
    return manager.usage()



@app.post('/api/gpu/selections')
async def create_gpu_selection():
    """Create a 60-second selection with up to ten 16 GB and ten 24 GB offers."""
    try:
        offers = await search_vast_offers(settings, limit=100)
        from app.gpu.offer_categories import select_offer_categories
        categories = select_offer_categories(
            offers,
            min_system_ram_gb=settings.min_system_ram_gb,
            min_disk_gb=settings.gpu_disk_gb,
            max_hourly_rate_usd=settings.gpu_hourly_rate_cap_usd,
            min_network_mbps=600,
            per_category=10,
        )
        eligible = [offer for group in categories.values() for offer in group]
        if not eligible:
            raise HTTPException(
                status_code=404,
                detail='No 16 GB or 24 GB GPU offers meet the RAM, disk, price and 600/600 Mbps network requirements.',
            )
        recommended = min(
            eligible,
            key=lambda offer: (offer.dph_total, -float(offer.reliability or 0)),
        )
        selection = GpuOfferSelection(settings.gpu_session_database_path, timeout_seconds=60)
        result = selection.create(eligible, recommended_offer_id=recommended.offer_id)
        result['recommended_offer'] = recommended.model_dump()
        result['offer_categories'] = {
            label: [offer.model_dump() for offer in group]
            for label, group in categories.items()
        }
        return result
    except HTTPException:
        raise
    except OfferSearchLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except (VastApiError, GpuSelectionError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

@app.get('/api/gpu/selections/{selection_id}')
async def get_gpu_selection(selection_id: str):
    try:
        return GpuOfferSelection(settings.gpu_session_database_path).get(selection_id)
    except GpuSelectionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post('/api/gpu/selections/{selection_id}/choose')
async def choose_gpu_offer(selection_id: str, offer_id: int = Query(gt=0)):
    try:
        return GpuOfferSelection(settings.gpu_session_database_path).choose(selection_id, offer_id)
    except GpuSelectionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc



@app.post('/api/gpu/instances/provision')
async def start_gpu_provisioning(selection_id: str):
    try:
        selection = GpuOfferSelection(settings.gpu_session_database_path).get(selection_id)
        offer_id = selection.get('selected_offer_id')
        if not offer_id:
            raise HTTPException(status_code=409, detail='Select a GPU offer before provisioning.')
        store = InstanceProvisioningStore(settings.gpu_session_database_path, timeout_seconds=960)
        selected_offer = next((item for item in selection.get('offers', []) if int(item['offer_id']) == int(offer_id)), None)
        if selected_offer is None:
            raise HTTPException(status_code=409, detail='Selected GPU offer is missing from its saved selection snapshot.')
        session = store.create(int(offer_id), offer_snapshot=selected_offer)
        task = provision_gpu_instance.apply_async(kwargs={'session_id': session['session_id'], 'offer_id': int(offer_id)}, task_id=f"provision-{session['session_id']}")
        return {**session, 'task_id': task.id}
    except HTTPException:
        raise
    except (ProvisioningError, GpuSelectionError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f'Could not start GPU provisioning: {exc}') from exc

@app.get('/api/gpu/instances/provision/{session_id}')
async def gpu_provisioning_status(session_id: str):
    try:
        return InstanceProvisioningStore(settings.gpu_session_database_path, timeout_seconds=360).get(session_id)
    except ProvisioningError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

@app.get('/api/gpu/instances/active')
async def active_gpu_instance():
    store = InstanceProvisioningStore(settings.gpu_session_database_path, timeout_seconds=360)
    return store.latest_ready() or {'status': 'not_ready'}

@app.get('/api/gpu/instances/{instance_id}')
async def gpu_instance_status(instance_id: int):
    """Read the current provider status for a persisted or manually selected instance."""
    if instance_id <= 0:
        raise HTTPException(status_code=400, detail='Invalid GPU instance ID.')
    try:
        instance = await build_orchestrator(settings).vast_client.get_instance(instance_id)
        return {"instance_id": instance_id, "provider": instance}
    except Exception as exc:
        raise HTTPException(status_code=502, detail='Could not retrieve GPU instance status.') from exc

@app.post('/api/gpu/instances/{instance_id}/shutdown')
async def shutdown_gpu_instance(instance_id: int):
    """Manually request safe shutdown of a persisted Vast.ai GPU instance."""
    if instance_id <= 0:
        raise HTTPException(status_code=400, detail='Invalid GPU instance ID.')
    try:
        orchestrator = build_orchestrator(settings)
        result = await orchestrator.session_manager.shutdown_instance(instance_id)
        return result
    except SessionLifecycleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail='Could not safely shut down GPU instance.') from exc


@app.get('/api/gpu/budget')
async def gpu_budget():
    """Return the durable monthly GPU cost ledger summary."""
    try:
        ledger = GpuCostLedger(
            settings.gpu_session_database_path,
            monthly_budget_usd=settings.max_monthly_gpu_budget_usd,
        )
        return ledger.summary()
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Could not read GPU budget ledger.') from exc

@app.post('/api/jobs/batches', response_model=BatchSubmitResponse, status_code=202)
async def submit_batch(request: BatchSubmitRequest):
    """Queue one batch; Redis SET-NX prevents duplicate submissions by batch ID."""
    try:
        daily = build_orchestrator(settings).daily_session_manager
        if daily is not None and not daily.accepting_batches():
            raise HTTPException(status_code=409, detail='Daily GPU cutoff reached (23:15 Asia/Colombo); new batches are not accepted.')
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Could not verify daily GPU admission window.') from exc
    ready = InstanceProvisioningStore(settings.gpu_session_database_path, timeout_seconds=360).latest_ready()
    if not ready or int(ready['offer_id']) != request.offer_id:
        raise HTTPException(status_code=409, detail='A matching GPU instance must be provisioned and LTX-2.5 verified before video generation.')
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    key = f'vidstudio:batch-submit:{request.batch_id}'
    try:
        accepted = redis_client.set(key, 'queued', nx=True, ex=7 * 24 * 60 * 60)
        if not accepted:
            raise HTTPException(status_code=409, detail='A batch with this ID has already been submitted.')
        try:
            jobs_json = json.dumps([job.model_dump() for job in request.jobs])
            task = run_gpu_batch.apply_async(
                kwargs={
                    'batch_id': request.batch_id,
                    'offer_id': request.offer_id,
                    'jobs_json': jobs_json,
                },
                task_id=request.batch_id,
            )
        except Exception:
            redis_client.delete(key)
            raise
    except RedisError as exc:
        raise HTTPException(status_code=503, detail='Redis queue is unavailable.') from exc
    finally:
        redis_client.close()
    return BatchSubmitResponse(batch_id=request.batch_id, task_id=task.id, status='queued')


@app.get('/api/media/presign')
async def presign_media_download(key: str = Query(min_length=1, max_length=1024)):
    """Return a short-lived signed R2 URL for a verified generated video."""
    if not key.startswith("reels/") or ".." in Path(key).parts or "\\" in key:
        raise HTTPException(status_code=400, detail="Invalid media object key.")
    if not all((settings.r2_account_id, settings.r2_access_key_id.get_secret_value(),
                settings.r2_secret_access_key.get_secret_value(), settings.r2_bucket)):
        raise HTTPException(status_code=503, detail="R2 storage is not configured.")
    import boto3
    from botocore.config import Config
    client = boto3.client(
        "s3",
        endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.r2_access_key_id.get_secret_value(),
        aws_secret_access_key=settings.r2_secret_access_key.get_secret_value(),
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )
    try:
        url = client.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.r2_bucket, "Key": key},
            ExpiresIn=settings.r2_presigned_url_expiry_seconds,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Could not create a secure media download link.") from exc
    return {"url": url, "expires_in": settings.r2_presigned_url_expiry_seconds}


@app.get('/api/jobs/batches/{batch_id}')
async def get_batch_status(batch_id: str):
    """Return durable GPU session state, or Celery state before the worker starts."""
    if not batch_id or len(batch_id) > 100:
        raise HTTPException(status_code=400, detail='Invalid batch ID.')
    try:
        snapshot = build_orchestrator(settings).session_manager.get_batch(batch_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Could not read batch state.') from exc
    if snapshot is not None:
        return snapshot
    result = AsyncResult(batch_id, app=celery_app)
    return {'batch_id': batch_id, 'status': result.state.lower(), 'task_id': batch_id}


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
