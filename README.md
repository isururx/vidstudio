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

## Frontend setup

In a separate PowerShell terminal:

    cd frontend
    npm install
    npm run dev

The React dashboard opens the GPU offer selection screen. It loads eligible offers, starts a 60-second timer, and lets you select an offer manually. If the timer expires, the backend resolves the selection to its recommended offer. Set `VITE_API_URL` in `frontend/.env.local` if the API is not at `http://127.0.0.1:8000`.

## Timed GPU selection API

- `POST /api/gpu/selections` searches eligible offers and creates a 60-second selection.
- `POST /api/gpu/selections/{selection_id}/choose?offer_id={id}` records a manual choice while the window is open.
- `GET /api/gpu/selections/{selection_id}` returns the current choice and automatically resolves to the recommended offer after expiry.

Selection does not rent a GPU. A GPU is only rented when a production batch is submitted.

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

## GPU budget and daily session

The SQLite cost ledger tracks active GPU time and atomically reserves the remaining monthly budget before a daily GPU rental. One daily warm GPU holds that reservation until confirmed shutdown; this prevents concurrent provisioning from admitting a second rental against the same remaining budget. The ledger is an estimate based on the configured hourly offer rate; reconcile it against the provider invoice.

A running daily instance is reused across batches. When the queue drains, it receives a five-minute idle grace period. Celery Beat checks cleanup every 30 seconds. The default daily admission cutoff is 23:15 in Asia/Colombo; active work is allowed to drain. Configure these values with `GPU_IDLE_TIMEOUT_SECONDS`, `GPU_SESSION_TIMEZONE`, and `GPU_DAILY_CUTOFF_TIME`.

## Architecture

- `frontend/`: React + Vite dashboard
- `backend/`: FastAPI API and GPU orchestration
- `backend/app/worker/`: Celery worker tasks
- `backend/app/gpu/`: Vast.ai, ComfyUI, media output, R2 and session lifecycle
