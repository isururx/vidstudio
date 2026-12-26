# VidStudio Desktop Architecture

## Product goal

VidStudio is a Windows desktop client for submitting and monitoring LTX-2.5 video-generation jobs on a Vast.ai instance that the user provisions manually. The application does not rent, stop, destroy, or otherwise manage GPU instances.

## V1 decisions

- Platform: Windows 10/11 x64.
- Desktop shell: Tauri 2.
- UI: React + TypeScript + Vite.
- GPU provider: Vast.ai, using a user-supplied instance ID and API key.
- Generation engine: ComfyUI HTTP API and WebSocket.
- Model/workflow: LTX-2.5, using an imported or bundled ComfyUI API-format workflow.
- Queue: persistent local queue; one active generation per connected instance in V1.
- Output: download to a user-selected local folder.
- Local persistence: SQLite for connection profile metadata, job state, and output records.
- No hosted VidStudio backend, Redis, Celery, cloud object storage, or automatic GPU lifecycle management in V1.

## Runtime architecture

```text
React UI
  | Tauri invoke/events
  v
Tauri Rust core
  |-- Credential store (Windows Credential Manager / keyring)
  |-- SQLite (jobs, settings metadata, output index)
  |-- Vast.ai client (instance lookup only)
  |-- ComfyUI HTTP client (/system_stats, /prompt, /history, /view)
  |-- ComfyUI WebSocket client (/ws)
  |-- Download manager (stream output to selected folder)
  v
Manually provisioned Vast.ai instance
  |-- ComfyUI API
  |-- LTX-2.5 workflow and models
  v
Generated output files
```

The React layer must not receive or persist the raw Vast.ai API key. Rust commands own credentials and all network calls. The UI receives redacted connection status and job events.

## Connecting to an instance

1. User enters a Vast.ai instance ID and API key.
2. Rust calls the authenticated Vast.ai instance-details endpoint.
3. Validate that the instance exists and is running.
4. Resolve the ComfyUI public endpoint from the instance's public IP and exposed TCP port mapping for container port 8188.
5. Probe ComfyUI with `GET /system_stats`.
6. Store the instance ID and a credential reference; do not store the API key in SQLite or logs.

Do not assume the public port is 8188. Vast.ai port mappings can map container port 8188 to a different external host port. If no mapping exists, show the user how to expose ComfyUI port 8188 in the instance configuration. Do not guess an SSH endpoint as a ComfyUI endpoint.

## Generation lifecycle

1. Validate prompt, generation parameters, output folder, and workflow.
2. Add a queued job to SQLite with a stable local job ID.
3. When the queue is idle, submit the ComfyUI API-format workflow to `POST /prompt`, injecting the prompt and settings through a validated workflow adapter.
4. Save the returned ComfyUI prompt ID and mark the job running.
5. Subscribe to `/ws?clientId=...` for progress/execution events. Also poll `/history/{prompt_id}` as a recovery mechanism.
6. On successful completion, inspect history outputs and download video files through `/view` into a temporary file in the chosen output folder.
7. Verify the downloaded file exists and has non-zero size; then atomically rename it to its final name.
8. Mark the job completed and expose playback/open-folder actions.
9. On failure, preserve diagnostics and allow retry. Never delete the GPU instance or its data.

## Queue and recovery rules

- V1 runs one generation at a time per connected ComfyUI instance.
- Jobs are persisted before submission.
- A job with a known ComfyUI prompt ID is reconciled against ComfyUI history after app restart or connection loss.
- A queued job without a prompt ID can safely remain queued.
- An ambiguous submission (network failure after POST /prompt but before receiving the response) must be marked `submission_unknown`; do not automatically resubmit because that could create duplicate GPU work. Provide a manual reconcile/retry action.
- WebSocket progress is best-effort; history polling is the source of truth for completion.
- Do not mark a job complete until the output has been downloaded and verified locally.

Suggested job states: `queued`, `submitting`, `submission_unknown`, `running`, `downloading`, `completed`, `failed`, `cancel_requested`, `cancelled`.

## Security

- Store the Vast.ai API key in Windows Credential Manager through a Rust keyring integration.
- Never put credentials in frontend localStorage, SQLite, URLs, logs, crash reports, or exported job metadata.
- Redact authorization headers and sensitive response fields.
- Restrict Tauri capabilities to the minimum required commands.
- Validate the ComfyUI endpoint derived from the Vast.ai instance details before connecting.
- Do not expose an arbitrary URL-fetch command to the frontend.

## Initial screens

1. **Connection** — instance ID, API key setup, connection test, instance state, ComfyUI readiness.
2. **Generate** — prompt, workflow/profile, resolution, duration, seed, output folder, submit.
3. **Queue** — queued/running/completed/failed jobs, progress, retry, remove queued job.
4. **Library / Player** — locally downloaded outputs, playback, reveal in Explorer, rename/delete local file.
5. **Settings** — default output folder, workflow import, connection management.

## Repository layout

```text
vidstudio/
  README.md
  docs/
    architecture.md
  desktop/
    src/                 # React + TypeScript UI
    src-tauri/
      src/               # Rust commands and services
      capabilities/
      tauri.conf.json
  workflows/
    ltx25/               # versioned API-format workflow templates
```

## Delivery milestones

### M0 — Desktop foundation
- Tauri 2 + React + TypeScript project.
- Windows development/build instructions.
- Navigation shell and persistent settings.

### M1 — Vast.ai connection
- Secure API-key storage.
- Instance lookup and state validation.
- ComfyUI endpoint resolution from port mappings.
- ComfyUI health check.

### M2 — Single-job generation
- LTX-2.5 workflow import/validation.
- Prompt submission.
- WebSocket events and history polling.
- Download and playback of a completed video.

### M3 — Persistent queue
- SQLite-backed queue.
- Sequential execution.
- Restart recovery and ambiguous-submission handling.
- Retry and job diagnostics.

### M4 — Packaging and hardening
- Windows installer.
- Credential, network, and filesystem tests.
- Clear connection and generation error messages.

## Explicitly out of scope for V1

- Creating, renting, stopping, or destroying Vast.ai instances.
- Automatic GPU offer selection or cost management.
- Redis, Celery, FastAPI, Supabase, Cloudflare R2, and hosted orchestration.
- Multi-user accounts or remote synchronization.
- Parallel jobs across multiple GPUs.
