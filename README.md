# VidStudio

VidStudio is a Windows desktop client for generating LTX-2.5 videos on a manually provisioned Vast.ai GPU instance.

The desktop app connects to your Vast.ai instance, discovers the exposed ComfyUI endpoint, submits video-generation requests, manages a persistent local queue, downloads completed videos to a folder you choose, and plays them locally.

## V1 architecture

- **Desktop:** Tauri 2
- **Frontend:** React + TypeScript + Vite
- **Native services:** Rust
- **GPU provider:** Vast.ai (user-provisioned instance; no automatic rental or shutdown)
- **Generation engine:** ComfyUI API + WebSocket
- **Video model:** LTX-2.5
- **Queue and job history:** local SQLite database
- **Credentials:** Windows Credential Manager
- **Video outputs:** user-selected local folder

There is no hosted backend, Redis, Celery, or cloud storage dependency in V1.

## User workflow

1. Provision a Vast.ai instance manually with ComfyUI and the required LTX-2.5 models.
2. Enter the Vast.ai instance ID and API key in VidStudio.
3. VidStudio checks the instance and resolves the public ComfyUI endpoint using the exposed container port mapping.
4. Enter a prompt and generation settings, then submit the job.
5. VidStudio processes queued jobs sequentially and monitors ComfyUI using WebSocket events plus history polling.
6. Completed videos are downloaded and verified in the selected local output folder.
7. Play the video in the built-in library/player.

**VidStudio does not create, rent, stop, or destroy Vast.ai instances.**

## Development setup (Windows)

Prerequisites:
- Node.js 20 LTS or newer
- Rust stable toolchain
- Microsoft C++ Build Tools (MSVC)
- WebView2 Runtime

Install dependencies and run the desktop UI:

```powershell
cd desktop
npm install
npm run tauri dev
```

The current M0 scaffold provides the desktop shell and UI layout. Vast.ai connection, native folder selection, queue persistence, ComfyUI generation, and playback are not wired yet; those are the next implementation milestones.

To create a Windows installer after implementation:

```powershell
npm run tauri build
```

## Important connection note

Do not assume that the public ComfyUI port is always 8188. Vast.ai may map container port 8188 to a different external host port. The instance must expose ComfyUI's port, and VidStudio will resolve the mapped endpoint from the instance details. SSH connection information is not a ComfyUI API endpoint.

## Development milestones

See [docs/architecture.md](docs/architecture.md) for the complete architecture and recovery rules.

- M0: Tauri desktop foundation and UI shell — scaffolded
- M1: secure Vast.ai connection and ComfyUI health check
- M2: single-job LTX-2.5 generation, download, and playback
- M3: persistent sequential queue and restart recovery
- M4: Windows packaging and hardening

## Security

- Keep your Vast.ai API key private.
- Credentials must be stored in Windows Credential Manager, not frontend storage or SQLite.
- Never commit API keys, instance access tokens, or private workflow assets.
