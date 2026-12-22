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
