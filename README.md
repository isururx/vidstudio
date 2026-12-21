# VidStudio

Personal AI video-generation studio using React/Vite, FastAPI, Vast.ai, ComfyUI and LTX-2.5.

## Current milestone

- Read-only Vast.ai marketplace discovery and cost-aware GPU candidate ranking.
- Guarded automated benchmark runner: provisions one temporary Vast.ai instance, waits for a preconfigured ComfyUI service, submits a ComfyUI API workflow, records benchmark metrics in SQLite, and attempts instance destruction in a finally cleanup block.
- GPU rental is never triggered by the offers command. Benchmark execution is dry-run unless both --execute and --confirm are supplied.

## GPU policy

- Capability before price; reject incompatible offers regardless of cost.
- Use 32 GB VRAM as a conservative initial production screening target.
- RTX 3090/4090 (24 GB) and smaller cards remain experimental until the exact optimized workflow passes benchmarking.
- Production selection requires an explicit matching benchmark approval.
- USD 15/month is a hard ceiling, not a spending target.

## Backend setup (Windows PowerShell)

    cd backend
    py -3 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements.txt
    Copy-Item .env.example .env

Put your Vast.ai API key and Cloudflare R2 credentials in backend/.env. Never commit .env or share credentials.

    python -m app.cli offers --limit 50
    python -m pytest
    uvicorn app.main:app --reload --port 8000

## Automated GPU benchmark setup

The benchmark runner does not guess how to install LTX-2.5. Configure a Vast.ai template (recommended) or Docker image that already contains:

- ComfyUI running on 0.0.0.0:8188
- The exact LTX-2.5 model files and required ComfyUI custom nodes
- A compatible Python/PyTorch/CUDA environment
- Container port 8188 exposed

Set BENCHMARK_TEMPLATE_HASH in .env. Export a ComfyUI API-format workflow JSON (not the regular UI workflow) to workflows/ltx_benchmark_api.json. Use a small, repeatable test with known resolution, duration, FPS and output settings.

First run a dry-run (does not rent anything):

    python -m app.cli benchmark --offer-id 12345

Only after checking the selected offer, template and spend limits, explicitly enable paid execution:

    python -m app.cli benchmark --offer-id 12345 --execute --confirm

Safety limits are configured with BENCHMARK_HOURLY_CAP_USD, BENCHMARK_MAX_SPEND_USD, and BENCHMARK_MAX_RUNTIME_MINUTES. The runner checks the offer is still available, limits projected workflow cost, polls the instance and ComfyUI, and attempts to destroy the instance after success or failure. If cleanup fails, inspect the Vast.ai console immediately. Cost estimates use advertised hourly rate and elapsed time; provider disk/network charges may differ.

Results are stored locally at backend/data/benchmarks.sqlite3. The current runner does not upload benchmark output videos to R2 or automatically approve production GPUs.

## Ephemeral Hugging Face model downloads

Production GPU sessions will download only the selected model profile directly into the temporary ComfyUI instance. The model files are not stored in a persistent cloud volume.

Install the backend requirements, then run this command on the GPU instance (or from an environment that can access its ComfyUI filesystem):

    python -m app.cli bootstrap-models --comfyui-dir /workspace/ComfyUI --profile video

Profiles:
- `video`: LTX transformer, Gemma 12B text encoder and video VAE.
- `video_audio`: video profile plus the LTX audio VAE.
- `video_enhanced`: video profile plus the latent spatial upscaler.

Optional prompt enhancement model:

    python -m app.cli bootstrap-models --comfyui-dir /workspace/ComfyUI --profile video --include-gemma-e2b

Set `HF_TOKEN` in the GPU instance environment only if the selected repository requires authentication. Do not put tokens in command-line arguments, source control or logs. The downloader uses Hugging Face Hub's local download cache and can be rerun to reuse completed files. A successful download only confirms that files exist; the chosen ComfyUI workflow must still be tested against the exact model filenames and custom-node versions.

This is the first model-bootstrap slice, not yet the complete production lifecycle. The next stage must provision the GPU, run this bootstrap inside the instance, execute queued workflows, transfer and verify outputs, and only then destroy the instance.

## Private output transfer with Tailscale

The Windows machine is the permanent output destination. Run VidStudio's FastAPI backend on Windows and keep its transfer endpoint reachable only over your tailnet.

1. Install Tailscale on Windows and sign in to the tailnet.
2. Install Tailscale in the Vast.ai template. Create a short-lived, tagged, ephemeral auth key in the Tailscale admin console; inject it as `TAILSCALE_AUTH_KEY` in the Vast template environment. Do not commit it.
3. Set `TRANSFER_TOKEN` in `backend/.env` to a separate long random secret. Set `TRANSFER_OUTPUT_DIR` to the local output folder.
4. Start the backend on Windows: `uvicorn app.main:app --host 0.0.0.0 --port 8000`. Restrict Windows Firewall inbound TCP/8000 to the Tailscale interface or tailnet source range. Never port-forward this endpoint publicly.
5. In the Vast template environment, set `VIDSTUDIO_TAILSCALE_HOST` to the Windows PC's Tailscale IP or MagicDNS name, `VIDSTUDIO_TRANSFER_TOKEN` to the same transfer token, and supply `VIDSTUDIO_JOB_ID` for the current job.
6. After ComfyUI finishes writing outputs, run `scripts/gpu_tailscale_transfer.sh` inside the GPU instance.

The receiver responds with the saved path, byte count and SHA-256. A successful HTTP response is not enough for production cleanup: the orchestrator must compare the expected output list and hashes before destroying the GPU instance. Do not destroy an instance when transfer fails.

The current script transfers regular files directly under `/workspace/ComfyUI/output`. It is an integration foundation, not yet the complete automated batch lifecycle.

## Architecture

- frontend/: React + Vite dashboard (planned)
- backend/: FastAPI and GPU orchestration
- backend/app/gpu/: Vast.ai client, candidate classification, ranking and benchmark runner
- backend/tests/: unit tests
- docs/: architecture and benchmark policy

## Safety

Offer discovery is read-only. Benchmark rental requires explicit --execute --confirm, configured price/runtime/spend caps and a preconfigured ComfyUI/LTX template. Instance destruction is permanent and removes its local data.
