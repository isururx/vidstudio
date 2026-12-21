"""Receive completed GPU outputs over the private Tailscale network."""

import hashlib
import os
import re
from pathlib import Path


class TransferError(RuntimeError):
    pass


def _safe_job_id(job_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", job_id):
        raise TransferError("Invalid job ID.")
    return job_id


async def receive_output_stream(
    *,
    job_id: str,
    filename: str,
    chunks,
    output_dir: str | Path,
    max_bytes: int,
) -> dict:
    safe_job_id = _safe_job_id(job_id)
    safe_name = Path(filename).name
    if safe_name != filename or safe_name in {"", ".", ".."}:
        raise TransferError("Invalid output filename.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,180}", safe_name):
        raise TransferError("Output filename contains unsupported characters.")

    root = Path(output_dir).expanduser().resolve()
    target_dir = (root / safe_job_id).resolve()
    if root not in target_dir.parents:
        raise TransferError("Output path escaped the configured directory.")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / safe_name
    temporary = target.with_name(target.name + ".partial")

    digest = hashlib.sha256()
    received = 0
    try:
        with temporary.open("wb") as handle:
            async for chunk in chunks:
                if not chunk:
                    continue
                received += len(chunk)
                if received > max_bytes:
                    raise TransferError(f"Output exceeds the {max_bytes} byte limit.")
                digest.update(chunk)
                handle.write(chunk)
        if received == 0:
            raise TransferError("Received an empty output file.")
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    return {
        "job_id": safe_job_id,
        "filename": safe_name,
        "path": str(target),
        "size_bytes": received,
        "sha256": digest.hexdigest(),
        "verified": True,
    }
