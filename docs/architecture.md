# VidStudio architecture

## Components

1. React + Vite: simple dashboard.
2. FastAPI: application API.
3. Redis + Celery: background jobs (later milestone).
4. Supabase PostgreSQL: projects, jobs, benchmark results and audit events.
5. GPU orchestrator: offer search, qualification, provisioning and lifecycle.
6. ComfyUI: workflow runtime on rented GPU instances.
7. LTX-2.5: initial video model.
8. Cloudflare R2: generated media storage.

## Safety boundaries

The first milestone only searches marketplace offers. Provisioning must be a separate explicit action requiring user confirmation, budget verification and an idempotency key. Destroy only after queued jobs are reconciled and output files are persisted.

## Qualification

VRAM is a first-pass filter, not proof of compatibility. A benchmark signature must record GPU, ComfyUI version, PyTorch/CUDA, workflow revision, model/quantization, resolution, duration, FPS, audio setting, peak VRAM, wall time and outcome. 32 GB+ is a conservative screening target; 24 GB cards remain experimental until their exact workflow passes.
