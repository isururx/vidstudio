"""Cloudflare R2 storage using its S3-compatible API."""

import hashlib
import mimetypes
import re
from pathlib import Path

import boto3
from botocore.config import Config


class R2StorageError(RuntimeError):
    pass


def upload_file_to_r2(
    *,
    file_path: str | Path,
    page_id: str,
    job_id: str,
    account_id: str,
    access_key_id: str,
    secret_access_key: str,
    bucket: str,
) -> dict:
    source = Path(file_path).expanduser().resolve()
    if not source.is_file():
        raise R2StorageError(f"Output file does not exist: {source}")
    for label, value in (("page_id", page_id), ("job_id", job_id)):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
            raise R2StorageError(f"Invalid {label}.")
    if not all((account_id, access_key_id, secret_access_key, bucket)):
        raise R2StorageError("R2 credentials and bucket must be configured.")

    key = f"reels/{page_id}/{job_id}/{source.name}"
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    sha256 = digest.hexdigest()
    size_bytes = source.stat().st_size
    content_type = mimetypes.guess_type(source.name)[0] or "application/octet-stream"

    client = boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4", retries={"max_attempts": 4, "mode": "standard"}),
    )
    try:
        with source.open("rb") as handle:
            client.upload_fileobj(
                handle,
                bucket,
                key,
                ExtraArgs={"ContentType": content_type, "Metadata": {"sha256": sha256}},
            )
        # Confirm that R2 can see the complete object and its upload metadata
        # before reporting success to the caller or allowing GPU cleanup.
        remote = client.head_object(Bucket=bucket, Key=key)
    except Exception as exc:
        raise R2StorageError(f"R2 upload or verification failed: {exc}") from exc

    remote_size = remote.get("ContentLength")
    remote_sha256 = (remote.get("Metadata") or {}).get("sha256")
    if remote_size != size_bytes:
        raise R2StorageError(
            f"R2 verification failed: expected {size_bytes} bytes, found {remote_size!r}."
        )
    if remote_sha256 != sha256:
        raise R2StorageError("R2 verification failed: SHA-256 metadata does not match.")

    return {
        "bucket": bucket,
        "key": key,
        "size_bytes": size_bytes,
        "sha256": sha256,
        "content_type": content_type,
        "uploaded": True,
        "verified": True,
    }
