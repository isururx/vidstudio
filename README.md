# VidStudio

Personal AI video-generation studio using React/Vite, FastAPI, Vast.ai, ComfyUI and LTX-2.5.

## Backend setup (Windows PowerShell)

    cd backend
    py -3 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements.txt
    Copy-Item .env.example .env

Configure Vast.ai, Cloudflare R2 and Redis values in `backend/.env`. Never commit the real file or share credentials.

Start Redis locally (Docker required):

    docker run --name vidstudio-redis -p 6379:6379 -d redis:7-alpine

Start the API in one terminal:

    uvicorn app.main:app --reload --port 8000

Start the Celery worker in a second terminal, from `backend/`:

    celery -A app.worker.celery_app:celery_app worker --loglevel=INFO --pool=solo

The solo pool is a straightforward Windows development option. For production, run the worker on Linux with a process pool and a managed Redis service.

## Production batch API

Submit a batch with `POST /api/jobs/batches`:

    {
      "batch_id": "batch-001",
      "offer_id": 12345,
      "jobs": [
        {
          "job_id": "science-001",
          "page_id": "science",
          "payload": {
            "workflow": {}
          }
        }
      ]
    }

The workflow value must be a valid ComfyUI API-format workflow. Check progress with `GET /api/jobs/batches/batch-001`.

Redis SET-NX submission keys prevent duplicate API submissions for the same batch ID for seven days. Celery uses late acknowledgements, one prefetched task, and worker-loss rejection. GPU session state remains in SQLite; Redis is the queue/result backend.

## GPU and storage safety

- One rented GPU is reused across all jobs in a batch.
- The selected offer is rechecked against the live marketplace and configured hourly, VRAM, RAM and disk limits.
- Outputs are uploaded to Cloudflare R2 and verified by object size and SHA-256 metadata.
- The GPU is destroyed only after all outputs have verified successfully.
- Generation, download, upload or verification failures preserve the instance ID and do not trigger automatic GPU destruction.\n- Failed batches can be resumed on the original, explicitly running instance; completed uploads are skipped.\n- Expired worker leases can be reclaimed without renting a replacement GPU.

**Recovery safety:** retries are bounded and recovery always targets the original persisted instance. If the original instance cannot be confirmed running, recovery is blocked rather than silently renting another GPU. Batches interrupted before the instance ID is durably recorded require manual review.

Redis is not the durable source of GPU lifecycle truth; the SQLite session database is. Back up that database and keep it on persistent storage shared by the API and worker. Do not run multiple workers against separate local copies.

## Tests

Run from `backend/`:

    python -m pytest -q

Tests must use mocked Vast.ai, ComfyUI and R2 dependencies. Do not rent a real GPU during development.

## GPU budget

The configured hourly cap is a per-offer guard, not a monthly spend ledger. The USD 15 monthly budget is not yet enforced across all GPU sessions. Do not treat the current queue as a hard monthly budget control.

## Architecture

- `frontend/`: React + Vite dashboard
- `backend/`: FastAPI API and GPU orchestration
- `backend/app/worker/`: Celery worker tasks
- `backend/app/gpu/`: Vast.ai, ComfyUI, media output, R2 and session lifecycle
