# VidStudio

VidStudio is a Windows desktop client for generating LTX-2.5 videos on a manually provisioned Vast.ai GPU instance.

The active desktop implementation is **Python + PySide6**. The previous Tauri/React scaffold is retained temporarily under `desktop/` while the Python migration is developed in `desktop-python/`.

## Run on Windows

Requirements: Windows 10/11, Python 3.11+, and a manually provisioned Vast.ai instance with ComfyUI and LTX-2.5 for generation features.

```powershell
cd desktop-python
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m vidstudio.main
```

If PowerShell blocks environment activation:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m vidstudio.main
```

See [desktop-python/README.md](desktop-python/README.md) for details.

## V1 architecture

- **Desktop UI:** PySide6
- **Application language:** Python 3.11+
- **GPU provider:** Vast.ai (user-provisioned instance; no automatic rental or shutdown)
- **Generation engine:** ComfyUI HTTP API + WebSocket
- **Video model:** LTX-2.5
- **Queue and job history:** local SQLite database
- **Credentials:** Windows Credential Manager via Python keyring
- **Video outputs:** user-selected local folder

There is no hosted backend, Redis, Celery, Supabase, or cloud storage dependency in V1.

## User workflow

1. Provision a Vast.ai instance manually with ComfyUI and the required LTX-2.5 models.
2. Enter the Vast.ai instance ID and API key in VidStudio.
3. VidStudio checks the instance and resolves the public ComfyUI endpoint using the exposed container port mapping.
4. Enter a prompt and generation settings, then submit the job.
5. VidStudio processes queued jobs sequentially and monitors ComfyUI using WebSocket events plus history polling.
6. Completed videos are downloaded and verified in the selected local output folder.
7. Play the video in the built-in library/player.

**VidStudio does not create, rent, stop, or destroy Vast.ai instances.**

## Important connection note

Do not assume that the public ComfyUI port is always 8188. Vast.ai may map container port 8188 to a different external host port. The instance must expose ComfyUI's port, and VidStudio will resolve the mapped endpoint from the instance details. SSH connection information is not a ComfyUI API endpoint.

## Development milestones

See [docs/architecture.md](docs/architecture.md) for the detailed lifecycle and recovery rules.

- M0: PySide6 desktop foundation and UI shell — initial scaffold
- M1: Vast.ai instance lookup, mapped ComfyUI endpoint discovery, and health check — implemented in the current branch
- M2: single-job LTX-2.5 generation, download, and playback
- M3: persistent sequential queue and restart recovery
- M4: Windows packaging and hardening

## Security

- Keep your Vast.ai API key private.
- Credentials must be stored in Windows Credential Manager, not UI state or SQLite.
- Never commit API keys, instance access tokens, or private workflow assets.
