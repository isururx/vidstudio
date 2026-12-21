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

## Ephemeral GPU session and Tailscale transfer

### Output transfer trust boundary

- The Windows PC runs the VidStudio FastAPI receiver and stores completed media under `TRANSFER_OUTPUT_DIR/<job_id>/`.
- The receiver must be reachable on the private Tailscale network only. Do not expose port 8000 to the public internet.
- The GPU instance joins the tailnet using a short-lived, tagged, ephemeral Tailscale auth key injected through the Vast template environment. Do not commit the key or pass it in source-controlled scripts.
- The receiver additionally requires `X-VidStudio-Transfer-Token`; use a long random secret different from the Tailscale auth key.
- The receiver validates job IDs and filenames, enforces a maximum file size, writes to a `.partial` file, atomically renames it after a complete stream, and returns the SHA-256 digest and byte count.
- The GPU transfer script retries uploads. The orchestrator must record each successful receiver response and verify the local file before instance destruction.
- Tailscale provides private network connectivity; it does not replace application-level authentication.

### Current implementation boundary

The authenticated receiver and GPU-side transfer script are implemented. The script expects Tailscale to be installed in the Vast template and expects the template to provide the environment variables documented in the README. The script currently transfers regular files directly under the ComfyUI output directory; nested output folders and selective per-job manifests are not yet supported.

The next orchestration slice must provision a production instance, start model bootstrap and ComfyUI, submit the batch, invoke the transfer script, verify every expected output against the receiver's response, and destroy the instance only after all outputs are confirmed. A transfer failure must leave the instance alive for retry or manual recovery.

## Safety boundaries

- Rental is never part of offer discovery.
- Paid benchmarking is opt-in and requires explicit CLI flags.
- Per-run hourly, projected spend and runtime limits are checked before rental.
- Destruction is permanent and deletes local instance data.
- If cleanup fails, the instance ID is recorded so the operator can destroy it manually.
- Advertised hourly cost is an estimate; actual charges can include disk/network costs and provider billing details.

## Benchmark signature

A production-grade benchmark should record GPU model/VRAM, system RAM, ComfyUI version, PyTorch/CUDA, workflow revision, model/quantization, resolution, duration, FPS, audio setting, peak VRAM, wall time and outcome. The current runner captures the offer/instance, wall time, observed VRAM, workflow result and estimated elapsed-time cost. More detailed environment fingerprinting and automatic production approval remain future work.
