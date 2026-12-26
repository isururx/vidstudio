# VidStudio Python Desktop

Python-native Windows desktop application built with PySide6.

## Requirements

- Windows 10/11 x64
- Python 3.11 or newer
- A manually provisioned Vast.ai instance running ComfyUI and the LTX-2.5 workflow

## Run locally

From PowerShell:

```powershell
cd desktop-python
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m vidstudio.main
```

If PowerShell blocks activation, run the app using the environment interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m vidstudio.main
```

## Current status

This is the first PySide6 UI foundation. It includes navigation for Dashboard, Create video, Generation queue, Video library and Settings. The initial Vast.ai instance connection flow is implemented: instance ID/API key entry, OS credential storage, public ComfyUI port discovery, and `/system_stats` health checking. ComfyUI workflow submission, persistent queue, video download and playback are not connected yet.

## Planned implementation

1. Vast.ai instance lookup and ComfyUI public-port discovery.
2. Secure API key storage through Windows Credential Manager (keyring).
3. ComfyUI HTTP + WebSocket client.
4. SQLite-backed sequential job queue and restart recovery.
5. Video download verification and local playback.
6. Windows executable packaging with PyInstaller.

VidStudio will not create, rent, stop or destroy Vast.ai instances.
