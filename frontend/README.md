# VidStudio frontend

Simple React + Vite dashboard for choosing a Vast.ai GPU offer.

## Run locally

From the repository root:

```powershell
cd frontend
npm install
npm run dev
```

The dashboard expects the FastAPI backend at `http://127.0.0.1:8000` by default.
To use another API origin, create `.env.local`:

```env
VITE_API_URL=http://127.0.0.1:8000
```

Start the backend separately from `backend/`:

```powershell
..venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

The GPU selection screen calls:
- `POST /api/gpu/selections` to retrieve eligible offers and start a 60-second selection.
- `POST /api/gpu/selections/{selection_id}/choose?offer_id={id}` to select an offer.
- `GET /api/gpu/selections/{selection_id}` to resolve the selection; after expiry, the backend returns the recommended offer as the automatic selection.

The frontend only selects an offer. It does not rent a GPU. Rental occurs only when a valid production batch is submitted to the backend.

## Generate a video

1. Select a GPU offer (or wait for the 60-second recommendation).
2. Enter a project/page ID using letters, numbers, underscores or hyphens.
3. Paste a **ComfyUI API-format workflow JSON** containing the LTX-2.5 generation graph.
4. Select **Generate video**. The frontend submits one job to `POST /api/jobs/batches` using the selected `offer_id`.
5. The dashboard polls `GET /api/jobs/batches/{batch_id}` and displays job state and verified R2 object keys.

Export the workflow from ComfyUI in API format. A regular ComfyUI UI/workflow JSON export is not the same format and will not run through the current backend. VidStudio currently submits the supplied API workflow unchanged; it does not yet rewrite a prompt node or synthesize a workflow from plain text.

The backend validates that each job contains a non-empty workflow object and that job IDs are unique within a batch. The worker runs ComfyUI, downloads video/GIF outputs, uploads them to Cloudflare R2, and only marks the job complete after R2 checksum/size verification.

The R2 bucket is private in this architecture. The dashboard therefore displays the verified object key, not a public playback URL. A later signed-URL endpoint can provide secure browser playback without making the bucket public.
