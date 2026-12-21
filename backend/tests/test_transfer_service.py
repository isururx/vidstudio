import hashlib

import pytest

from app.gpu.transfer_service import TransferError, receive_output_stream


class Chunks:
    def __init__(self, values):
        self.values = values

    def __aiter__(self):
        self._iterator = iter(self.values)
        return self

    async def __anext__(self):
        try:
            return next(self._iterator)
        except StopIteration:
            raise StopAsyncIteration


@pytest.mark.asyncio
async def test_receive_output_writes_and_hashes_file(tmp_path):
    result = await receive_output_stream(
        job_id="job_123",
        filename="final.mp4",
        chunks=Chunks([b"video-", b"bytes"]),
        output_dir=tmp_path,
        max_bytes=100,
    )
    target = tmp_path / "job_123" / "final.mp4"
    assert target.read_bytes() == b"video-bytes"
    assert result["sha256"] == hashlib.sha256(b"video-bytes").hexdigest()
    assert result["verified"] is True


@pytest.mark.asyncio
async def test_receive_output_rejects_path_traversal(tmp_path):
    with pytest.raises(TransferError, match="Invalid job ID"):
        await receive_output_stream(
            job_id="../escape",
            filename="final.mp4",
            chunks=Chunks([b"x"]),
            output_dir=tmp_path,
            max_bytes=100,
        )


@pytest.mark.asyncio
async def test_receive_output_removes_partial_file_when_too_large(tmp_path):
    with pytest.raises(TransferError, match="exceeds"):
        await receive_output_stream(
            job_id="job_123",
            filename="final.mp4",
            chunks=Chunks([b"123", b"456"]),
            output_dir=tmp_path,
            max_bytes=5,
        )
    assert not (tmp_path / "job_123" / "final.mp4").exists()
    assert not (tmp_path / "job_123" / "final.mp4.partial").exists()
