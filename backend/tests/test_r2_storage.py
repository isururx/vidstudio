import hashlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.gpu.r2_storage import R2StorageError, upload_file_to_r2


def _upload(video: Path):
    return upload_file_to_r2(
        file_path=video, page_id="science", job_id="job_001",
        account_id="acct", access_key_id="key", secret_access_key="secret",
        bucket="vidstudio-media",
    )


def test_upload_file_to_r2_builds_stable_key_and_verifies_object(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    payload = b"test-video"
    video.write_bytes(payload)
    client = MagicMock()
    client.head_object.return_value = {
        "ContentLength": len(payload),
        "Metadata": {"sha256": hashlib.sha256(payload).hexdigest()},
    }
    with patch("app.gpu.r2_storage.boto3.client", return_value=client) as factory:
        result = _upload(video)

    assert result["key"] == "reels/science/job_001/clip.mp4"
    assert result["size_bytes"] == len(payload)
    assert result["uploaded"] is True
    assert result["verified"] is True
    factory.assert_called_once()
    client.upload_fileobj.assert_called_once()
    client.head_object.assert_called_once_with(
        Bucket="vidstudio-media", Key="reels/science/job_001/clip.mp4"
    )
    assert client.upload_fileobj.call_args.kwargs["ExtraArgs"]["Metadata"]["sha256"] == result["sha256"]


def test_rejects_r2_object_with_wrong_size(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"test-video")
    client = MagicMock()
    client.head_object.return_value = {
        "ContentLength": 1,
        "Metadata": {"sha256": hashlib.sha256(b"test-video").hexdigest()},
    }
    with patch("app.gpu.r2_storage.boto3.client", return_value=client):
        with pytest.raises(R2StorageError, match="expected"):
            _upload(video)


def test_rejects_r2_object_with_wrong_sha256_metadata(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"test-video")
    client = MagicMock()
    client.head_object.return_value = {
        "ContentLength": len(b"test-video"),
        "Metadata": {"sha256": "incorrect"},
    }
    with patch("app.gpu.r2_storage.boto3.client", return_value=client):
        with pytest.raises(R2StorageError, match="SHA-256"):
            _upload(video)


def test_rejects_invalid_job_id(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"test")
    with pytest.raises(R2StorageError, match="Invalid job_id"):
        upload_file_to_r2(
            file_path=video, page_id="science", job_id="../escape",
            account_id="acct", access_key_id="key", secret_access_key="secret",
            bucket="vidstudio-media",
        )


def test_rejects_missing_file(tmp_path: Path):
    with pytest.raises(R2StorageError, match="does not exist"):
        upload_file_to_r2(
            file_path=tmp_path / "missing.mp4", page_id="science", job_id="job",
            account_id="acct", access_key_id="key", secret_access_key="secret",
            bucket="vidstudio-media",
        )
