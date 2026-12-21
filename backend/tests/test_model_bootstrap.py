from pathlib import Path

import pytest

from app.gpu import model_bootstrap


def test_download_model_profile_uses_expected_comfyui_directories(tmp_path, monkeypatch):
    (tmp_path / "main.py").write_text("# ComfyUI", encoding="utf-8")
    calls = []

    def fake_download(*, repo_id, filename, token, local_dir, resume_download):
        calls.append((repo_id, filename, Path(local_dir).name, token))
        target = Path(local_dir) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"model")
        return str(target)

    monkeypatch.setattr(model_bootstrap, "hf_hub_download", fake_download)
    paths = model_bootstrap.download_model_profile(
        comfyui_dir=tmp_path, profile="video", token="test-token"
    )

    assert len(paths) == 3
    assert [item[2] for item in calls] == ["diffusion_models", "text_encoders", "vae"]
    assert all(item[3] == "test-token" for item in calls)


def test_unknown_profile_is_rejected(tmp_path):
    (tmp_path / "main.py").write_text("# ComfyUI", encoding="utf-8")
    with pytest.raises(model_bootstrap.ModelBootstrapError, match="Unknown model profile"):
        model_bootstrap.download_model_profile(comfyui_dir=tmp_path, profile="invalid")


def test_missing_comfyui_root_is_rejected(tmp_path):
    with pytest.raises(model_bootstrap.ModelBootstrapError, match="main.py was not found"):
        model_bootstrap.download_model_profile(comfyui_dir=tmp_path)
