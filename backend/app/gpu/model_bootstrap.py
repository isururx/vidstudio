"""Download the selected LTX-2.5 model profile into a fresh ComfyUI instance."""

import os
from pathlib import Path

from huggingface_hub import hf_hub_download

from app.gpu.model_manifest import MODEL_PROFILES, OPTIONAL_MODEL_FILES


class ModelBootstrapError(RuntimeError):
    pass


def download_model_profile(
    *,
    comfyui_dir: str | Path,
    profile: str = "video",
    include_gemma_e2b: bool = False,
    token: str | None = None,
) -> list[Path]:
    """Download only the files required by a profile; safe to rerun/resume."""
    if profile not in MODEL_PROFILES:
        raise ModelBootstrapError(
            f"Unknown model profile '{profile}'. Choose one of: {', '.join(MODEL_PROFILES)}."
        )

    hf_token = token or os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
    root = Path(comfyui_dir).expanduser().resolve()
    if not (root / "main.py").is_file():
        raise ModelBootstrapError(f"ComfyUI main.py was not found under: {root}")

    files = list(MODEL_PROFILES[profile])
    if include_gemma_e2b:
        files.append(OPTIONAL_MODEL_FILES["gemma_e2b"])

    downloaded: list[Path] = []
    for model in files:
        models_root = root / "models"
        destination = models_root / model.directory
        destination.mkdir(parents=True, exist_ok=True)
        repo_filename = f"{model.directory}/{model.filename}"
        try:
            path = hf_hub_download(
                repo_id=model.repo_id,
                filename=repo_filename,
                token=hf_token,
                local_dir=str(models_root),
            )
        except Exception as exc:
            raise ModelBootstrapError(
                f"Failed downloading {model.repo_id}/{repo_filename}: {exc}"
            ) from exc
        model_path = Path(path)
        if not model_path.is_file() or model_path.stat().st_size == 0:
            raise ModelBootstrapError(f"Downloaded model is missing or empty: {model_path}")
        downloaded.append(model_path)

    return downloaded
