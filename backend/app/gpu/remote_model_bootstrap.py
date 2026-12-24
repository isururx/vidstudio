""""Secure SSH-based Hugging Face model bootstrap on a Vast.ai instance."""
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
    remote_script = r'''
import json, sys
from pathlib import Path
from huggingface_hub import hf_hub_download

root = Path(sys.argv[1]).expanduser()
token = sys.stdin.readline().strip()
if not token:
    raise RuntimeError("HF token was not received over SSH stdin")

items = json.loads(sys.argv[2])
print(json.dumps({"event": "bootstrap_started", "total": len(items)}), flush=True)
for index, item in enumerate(items, 1):
    target = root / "models"
    target.mkdir(parents=True, exist_ok=True)
    path = hf_hub_download(
        repo_id=item["repo_id"],
        filename=item["filename"],
        local_dir=str(target),
        token=token,
    )
    p = Path(path)
    if not p.is_file() or p.stat().st_size <= 0:
        raise RuntimeError("Downloaded model is missing or empty: " + str(p))
    print(json.dumps({
        "event": "model_downloaded",
        "index": index,
        "total": len(items),
        "filename": item["filename"],
        "size_bytes": p.stat().st_size,
        "path": str(p),
    }), flush=True)
print(json.dumps({"event": "bootstrap_complete", "downloaded": len(items)}), flush=True)
'''
    items = [{"repo_id": f.repo_id, "filename": f"{f.directory}/{f.filename}"} for f in files]
    script_arg = shlex.quote(remote_script)
    root_arg = shlex.quote(comfyui_dir)
    items_arg = shlex.quote(json.dumps(items))
    command = (
        "set -eu; "
        "for PY in "
        "/workspace/ComfyUI/.venv/bin/python "
        "/workspace/ComfyUI/venv/bin/python "
        "/venv/main/bin/python "
        "/opt/venv/bin/python "
        "/usr/local/bin/python3 "
        "/usr/bin/python3 "
        "python3 python; do "
        "if command -v \"$PY\" >/dev/null 2>&1 && "
        "\"$PY\" -c 'import huggingface_hub' >/dev/null 2>&1; then "
        "exec \"$PY\" -u -c " + script_arg + " " + root_arg + " " + items_arg + "; "
        "fi; "
        "done; "
        "echo 'No Python interpreter with huggingface_hub found. Checked ComfyUI and common Python paths.' >&2; "
        "exit 127"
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
                    await progress_callback(event, len(progress), len(files))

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
                    f"LTX-2.5 Hugging Face download exceeded {timeout_seconds} seconds."
                ) from exc

            await asyncio.gather(stdout_task, stderr_task)
            if proc.exit_status != 0:
                stderr = "".join(stderr_chunks)[-4000:]
                raise RemoteModelBootstrapError(
                    f"Remote Hugging Face download failed (exit {proc.exit_status}): {stderr or 'No stderr output.'}"
                )

            downloaded = [
                event for event in progress
                if event.get("event") == "model_downloaded"
            ]
            expected = {item["filename"] for item in items}
            confirmed = {event.get("filename") for event in downloaded}
            missing = sorted(expected - confirmed)
            if len(downloaded) != len(files) or missing:
                stderr = "".join(stderr_chunks)[-4000:]
                raise RemoteModelBootstrapError(
                    "Remote command exited successfully but did not confirm every model download. "
                    f"Confirmed {len(downloaded)}/{len(files)}; missing: {', '.join(missing) or 'unknown'}. "
                    f"Remote stderr: {stderr or 'No stderr output.'}"
                )

            return {
                "downloaded": downloaded,
                "elapsed_seconds": round(time.monotonic() - started, 1),
            }
    except RemoteModelBootstrapError:
        raise
    except Exception as exc:
        raise RemoteModelBootstrapError(f"Could not download LTX-2.5 models over SSH: {exc}") from exc
