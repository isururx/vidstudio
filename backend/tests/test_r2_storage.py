from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.gpu.r2_storage import R2StorageError, upload_file_to_r2


def test_upload_file_to_r2_builds_stable_key_and_metadata(tmp_path: Path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"test-video")
    client = MagicMock()
    with patch("app.gpu.r2_storage.boto3.client", return_value=client) as factory:
        result = upload_file_to_r2(
            file_path=video, page_id="science", job_id="job_001",
            account_id="acct", access_key_id="key", secret_access_key="secret",
            bucket="vidstudio-media",
        )
    assert result["key"] == "reels/science/job_001/clip.mp4"
    assert result["size_bytes"] == len(b"test-video")
    assert result["uploaded"] is True
    factory.assert_called_once()
    client.upload_fileobj.assert_called_once()
    assert client.upload_fileobj.call_args.kwargs["ExtraArgs"]["Metadata"]["sha256"] == result["sha256"]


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
