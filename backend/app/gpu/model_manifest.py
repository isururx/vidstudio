"""LTX-2.5 model manifest for ephemeral Vast.ai GPU sessions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelFile:
    repo_id: str
    filename: str
    directory: str
    required: bool = True


# Files are downloaded directly into ComfyUI's expected model directories.
# Keep filenames exact; ComfyUI workflows refer to these names.
MODEL_PROFILES: dict[str, tuple[ModelFile, ...]] = {
    "video": (
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors", "diffusion_models"),
        ModelFile("Lightricks/LTX-2.5", "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", "text_encoders"),
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-video-vae-conv-bf16.safetensors", "vae"),
    ),
    "video_audio": (
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors", "diffusion_models"),
        ModelFile("Lightricks/LTX-2.5", "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", "text_encoders"),
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-video-vae-conv-bf16.safetensors", "vae"),
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-audio-vae-bf16.safetensors", "vae"),
    ),
    "video_enhanced": (
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors", "diffusion_models"),
        ModelFile("Lightricks/LTX-2.5", "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", "text_encoders"),
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-video-vae-conv-bf16.safetensors", "vae"),
        ModelFile("Lightricks/LTX-2.5", "ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors", "latent_upscale_models"),
    ),
}

OPTIONAL_MODEL_FILES: dict[str, ModelFile] = {
    "gemma_e2b": ModelFile("Comfy-Org/gemma-4", "gemma4_e2b_it_int8_convrot.safetensors", "text_encoders"),
}
