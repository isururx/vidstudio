# VidStudio architecture

## Components

1. React + Vite: dashboard.
2. FastAPI: application API.
3. Redis + Celery: background jobs (planned).
4. Supabase PostgreSQL: projects, jobs, benchmark results and audit events (planned).
5. GPU orchestrator: offer search, qualification, provisioning and lifecycle.
6. ComfyUI: workflow runtime on rented GPU instances.
7. LTX-2.5: initial video model.
8. Cloudflare R2: generated media (planned).

## Automated benchmark flow

1. CLI dry-run displays selected offer, workflow and configured cost/time limits.
2. Paid run requires both --execute and --confirm.
3. Re-check the selected offer through the verified/rentable marketplace endpoint.
4. Enforce hourly ceiling and projected benchmark spend ceiling before provisioning.
5. Create one temporary instance from a preconfigured Vast template/image. The template must already contain ComfyUI, LTX-2.5 weights and required custom nodes.
6. Poll instance status; treat exited, unknown, offline and error states as terminal failures.
7. Resolve the mapped ComfyUI port, wait for /system_stats, submit the API-format workflow to /prompt, and poll /history/{prompt_id}.
8. Sample system stats for peak observed VRAM use and record workflow wall time.
9. Destroy the temporary instance in a finally block, including failed runs.
10. Persist result metadata in local SQLite.

## Ephemeral GPU session and Cloudflare R2 storage

### Output storage trust boundary

- Generated videos are uploaded directly from the GPU instance to a private Cloudflare R2 bucket using the S3-compatible API.
- Store the R2 account ID, access key ID, secret access key and bucket name as environment secrets. Never commit credentials or print them in logs.
- Scope the R2 API token to Object Read & Write for the VidStudio bucket only.
- Object keys follow `reels/{page_id}/{job_id}/{filename}`; page and job identifiers are validated before constructing the key.
- The uploader calculates SHA-256 and records it in object metadata alongside the byte count returned by the CLI.
- The orchestrator must verify the expected object exists and its metadata/size match before marking the output complete or destroying the GPU instance.
- A failed or incomplete upload must leave the GPU instance alive for retry or manual recovery.

### Current implementation boundary

The R2 S3-compatible upload service and local CLI smoke-test command are implemented. Automated batch orchestration, durable job metadata in Supabase, remote workflow execution and verified-output-gated instance destruction remain future work. The current upload command is intended for manual/local validation and should not be treated as a complete production job lifecycle.


## Safety boundaries

- Rental is never part of offer discovery.
- Paid benchmarking is opt-in and requires explicit CLI flags.
- Per-run hourly, projected spend and runtime limits are checked before rental.
- Destruction is permanent and deletes local instance data.
- If cleanup fails, the instance ID is recorded so the operator can destroy it manually.
- Advertised hourly cost is an estimate; actual charges can include disk/network costs and provider billing details.

## Benchmark signature

A production-grade benchmark should record GPU model/VRAM, system RAM, ComfyUI version, PyTorch/CUDA, workflow revision, model/quantization, resolution, duration, FPS, audio setting, peak VRAM, wall time and outcome. The current runner captures the offer/instance, wall time, observed VRAM, workflow result and estimated elapsed-time cost. More detailed environment fingerprinting and automatic production approval remain future work.
