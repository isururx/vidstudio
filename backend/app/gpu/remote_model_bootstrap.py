"""Install ComfyUI and bootstrap the required LTX-2.5 models over SSH."""
from __future__ import annotations

import asyncio
import json
import shlex
import time
from pathlib import Path
from typing import Any

import asyncssh

from app.gpu.model_manifest import MODEL_PROFILES


class RemoteModelBootstrapError(RuntimeError):
    pass


async def download_ltx_models_over_ssh(
    *,
    instance: dict[str, Any],
    private_key_path: str,
    username: str,
    comfyui_dir: str,
    hf_token: str,
    timeout_seconds: int,
    progress_callback,
) -> dict[str, Any]:
    host = instance.get("ssh_host") or instance.get("public_ipaddr") or instance.get("ip")
    port = instance.get("ssh_port")
    if not host or not port:
        raise RemoteModelBootstrapError("Vast instance does not expose SSH host/port mapping.")
    if not private_key_path or not Path(private_key_path).is_file():
        raise RemoteModelBootstrapError("GPU_SSH_PRIVATE_KEY_PATH must point to an existing SSH private key.")
    if not hf_token:
        raise RemoteModelBootstrapError("HF_TOKEN is required to download the LTX-2.5 model profile.")

    started = time.monotonic()
    files = MODEL_PROFILES["video"]
    items = [
        {"repo_id": model.repo_id, "filename": f"{model.directory}/{model.filename}"}
        for model in files
    ]
    remote_script = r'''
import json, os, shutil, subprocess, sys, time
from pathlib import Path

root = Path(sys.argv[1]).expanduser()
port = int(sys.argv[2])
token = sys.stdin.readline().strip()
if not token:
    raise RuntimeError("HF token was not received over SSH stdin")

def emit(event, **data):
    print(json.dumps({"event": event, **data}), flush=True)

root.parent.mkdir(parents=True, exist_ok=True)
if not (root / "main.py").is_file():
    emit("installing_comfyui", directory=str(root))
    if root.exists() and any(root.iterdir()):
        raise RuntimeError(f"ComfyUI directory exists but is not a ComfyUI checkout: {root}")
    root.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--depth", "1", "https://github.com/comfyanonymous/ComfyUI.git", str(root)],
        check=True,
    )

python = sys.executable
emit("installing_comfyui_dependencies")
subprocess.run([python, "-m", "pip", "install", "--upgrade", "pip"], check=True)
subprocess.run([python, "-m", "pip", "install", "-r", str(root / "requirements.txt")], check=True)
subprocess.run([python, "-m", "pip", "install", "huggingface_hub"], check=True)

try:
    import torch
except Exception as exc:
    raise RuntimeError(f"PyTorch is not installed in ComfyUI's Python environment: {exc}")
if not torch.cuda.is_available():
    raise RuntimeError("PyTorch cannot access CUDA on this GPU. ComfyUI will not be started with a CPU-only environment.")
emit("comfyui_dependencies_ready", torch_version=torch.__version__, cuda_version=torch.version.cuda,
     gpu_name=torch.cuda.get_device_name(0))

items = json.loads(sys.argv[3])
for index, item in enumerate(items, 1):
    target = root / "models"
    target.mkdir(parents=True, exist_ok=True)
    emit("downloading_model", index=index, total=len(items), filename=item["filename"])
    from huggingface_hub import hf_hub_download
    path = hf_hub_download(
        repo_id=item["repo_id"],
        filename=item["filename"],
        local_dir=str(target),
        token=token,
    )
    p = Path(path)
    if not p.is_file() or p.stat().st_size <= 0:
        raise RuntimeError("Downloaded model is missing or empty: " + str(p))
    emit("model_downloaded", index=index, total=len(items), filename=item["filename"],
         size_bytes=p.stat().st_size, path=str(p))

pid_file = root / "vidstudio-comfyui.pid"
log_file = root / "vidstudio-comfyui.log"
existing_pid = None
if pid_file.is_file():
    try:
        existing_pid = int(pid_file.read_text().strip())
        os.kill(existing_pid, 0)
    except Exception:
        existing_pid = None
if existing_pid is None:
    log = open(log_file, "ab", buffering=0)
    process = subprocess.Popen(
        [python, str(root / "main.py"), "--listen", "0.0.0.0", "--port", str(port)],
        cwd=str(root), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    pid_file.write_text(str(process.pid))
    emit("comfyui_starting", pid=process.pid, port=port)
else:
    emit("comfyui_already_running", pid=existing_pid, port=port)

emit("bootstrap_complete", downloaded=len(items))
'''
    items_arg = shlex.quote(json.dumps(items))
    command = (
        "set -eu; "
        "PY=''; "
        "for CANDIDATE in /workspace/ComfyUI/.venv/bin/python "
        "/workspace/ComfyUI/venv/bin/python /venv/main/bin/python "
        "/opt/venv/bin/python /usr/local/bin/python3 /usr/bin/python3 python3 python; do "
        "if command -v \"$CANDIDATE\" >/dev/null 2>&1; then PY=\"$CANDIDATE\"; break; fi; "
        "done; "
        "if [ -z \"$PY\" ]; then echo 'No Python interpreter found on the GPU instance.' >&2; exit 127; fi; "
        "exec \"$PY\" -u -c " + shlex.quote(remote_script) + " "
        + shlex.quote(comfyui_dir) + " 8188 " + items_arg
    )

    try:
        connect_deadline = started + min(timeout_seconds, 180)
        conn = None
        last_connect_error = None
        while time.monotonic() < connect_deadline:
            remaining = connect_deadline - time.monotonic()
            try:
                conn = await asyncssh.connect(
                    host,
                    port=int(port),
                    username=username,
                    client_keys=[private_key_path],
                    known_hosts=None,
                    connect_timeout=min(30, max(5, remaining)),
                )
                break
            except (OSError, asyncssh.Error, asyncio.TimeoutError) as exc:
                last_connect_error = exc
                await asyncio.sleep(min(5, max(0, connect_deadline - time.monotonic())))

        if conn is None:
            raise RemoteModelBootstrapError(
                f"Vast SSH endpoint {host}:{port} did not become reachable within "
                f"{min(timeout_seconds, 180)} seconds. Last connection error: {last_connect_error}"
            )

        async with conn:
            proc = await conn.create_process(command)
            proc.stdin.write(hf_token + "\n")
            await proc.stdin.drain()
            proc.stdin.write_eof()
            progress: list[dict[str, Any]] = []
            stderr_chunks: list[str] = []

            async def read_stdout() -> None:
                async for line in proc.stdout:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        event = {"event": "log", "message": line.rstrip()}
                    progress.append(event)
                    await progress_callback(event, len([
                        item for item in progress if item.get("event") == "model_downloaded"
                    ]), len(files))

            async def read_stderr() -> None:
                async for line in proc.stderr:
                    stderr_chunks.append(line)

            stdout_task = asyncio.create_task(read_stdout())
            stderr_task = asyncio.create_task(read_stderr())
            try:
                await asyncio.wait_for(
                    proc.wait(),
                    timeout=max(1, timeout_seconds - (time.monotonic() - started)),
                )
            except asyncio.TimeoutError as exc:
                proc.terminate()
                raise RemoteModelBootstrapError(
                    f"ComfyUI installation/model bootstrap exceeded {timeout_seconds} seconds."
                ) from exc
            await asyncio.gather(stdout_task, stderr_task)

            if proc.exit_status != 0:
                stderr = "".join(stderr_chunks)[-6000:]
                raise RemoteModelBootstrapError(
                    f"Remote ComfyUI/model setup failed (exit {proc.exit_status}): "
                    f"{stderr or 'No stderr output.'}"
                )

            downloaded = [
                event for event in progress if event.get("event") == "model_downloaded"
            ]
            expected = {item["filename"] for item in items}
            confirmed = {event.get("filename") for event in downloaded}
            missing = sorted(expected - confirmed)
            if len(downloaded) != len(files) or missing:
                raise RemoteModelBootstrapError(
                    "Remote setup exited successfully without confirming every LTX model. "
                    f"Confirmed {len(downloaded)}/{len(files)}; missing: {', '.join(missing) or 'unknown'}."
                )
            if not any(event.get("event") in {"comfyui_starting", "comfyui_already_running"} for event in progress):
                raise RemoteModelBootstrapError("LTX models downloaded but ComfyUI startup was not confirmed.")

            return {
                "downloaded": downloaded,
                "setup_events": progress,
                "elapsed_seconds": round(time.monotonic() - started, 1),
            }
    except RemoteModelBootstrapError:
        raise
    except Exception as exc:
        raise RemoteModelBootstrapError(f"Could not install ComfyUI/LTX-2.5 over SSH: {exc}") from exc
