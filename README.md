# VidStudio

Personal AI video-generation studio using React/Vite, FastAPI, Vast.ai, ComfyUI and LTX-2.5.

## Current milestone

M1 foundation: read-only Vast.ai marketplace discovery and cost-aware GPU candidate ranking. No rental, stop, or destroy actions are implemented yet.

## GPU policy

- Capability before price; reject incompatible offers regardless of cost.
- Discover RTX 30-series, RTX 40-series and larger-memory candidates.
- Use 32 GB VRAM as a conservative initial production screening target for the documented LTX workflow.
- RTX 3090/4090 (24 GB) and smaller cards remain experimental until the exact optimized workflow passes benchmarking.
- Production selection requires an explicit matching benchmark approval.
- Select the lowest advertised hourly rate among validated production candidates.
- USD 15/month is a hard ceiling, not a spending target.

## Backend setup (Windows PowerShell)

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Put your Vast.ai API key in `backend/.env`. Never commit `.env` or share the key.

```powershell
python -m app.cli offers --limit 50
python -m pytest
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

## Architecture

- `frontend/`: React + Vite dashboard (planned)
- `backend/`: FastAPI and GPU orchestration
- `backend/app/gpu/`: Vast.ai client, candidate classification and ranking
- `backend/tests/`: unit tests
- `docs/`: architecture and benchmark policy

## Safety

Offer discovery is read-only. Rental operations will be implemented separately, with explicit confirmation, budget reservation, idempotency, output persistence and cleanup verification.
