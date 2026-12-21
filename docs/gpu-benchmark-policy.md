# GPU benchmark policy

## Candidate families

### NVIDIA RTX 30 series
- RTX 3090 / 3090 Ti (24 GB): priority experiment
- RTX 3080 Ti (12 GB): experimental
- RTX 3080 12 GB / 10 GB: experimental

### NVIDIA RTX 40 series
- RTX 4090 (24 GB): priority experiment
- RTX 4080 / 4080 Super (16 GB): experimental
- RTX 4070 Ti Super (16 GB): experimental
- RTX 4070 Ti / 4070 Super (12 GB): experimental
- RTX 4060 Ti 16 GB / 8 GB and RTX 4060 8 GB: experimental

### Other candidates
- A40 48 GB
- RTX A6000 48 GB
- L40 48 GB
- A100 80 GB
- RTX 5090 32 GB

## Benchmark stages
1. Verify driver, CUDA, PyTorch and free disk.
2. Start pinned ComfyUI environment.
3. Load pinned LTX-2.5 workflow and model variant.
4. Run a short low-resolution smoke test.
5. Record peak VRAM and system RAM.
6. Test target 720p settings if smoke test passes.
7. Repeat to detect instability.
8. Calculate cost per successful output using actual billed compute and storage.

An offer is production-approved only when a benchmark with the same workflow signature passes. Lower-memory cards can remain experimental if they work with CPU offload or reduced settings. Do not infer compatibility from GPU model or VRAM alone.


## Automated benchmark runner (implemented)

The CLI benchmark runner can provision one temporary Vast.ai instance from a preconfigured template/image, wait for ComfyUI, submit one API-format workflow, sample VRAM usage, record wall time and estimated cost in SQLite, and attempt to destroy the instance in a finally block.

Required one-time preparation:
- Create a Vast.ai template/image with ComfyUI listening on 0.0.0.0:8188.
- Install the exact LTX-2.5 checkpoint/model files and custom nodes required by the benchmark workflow.
- Expose container port 8188.
- Export a ComfyUI API-format workflow JSON to the configured workflow path.

Paid execution is disabled unless both --execute and --confirm are supplied. Before provisioning, the runner rechecks that the offer is available, applies the configured hourly cap, reserves the configured maximum startup plus generation time against the per-run spend cap, and checks the monthly GPU budget against recorded benchmark estimates.

The current implementation is a first automated lifecycle milestone. It records metadata in local SQLite; it does not yet persist benchmark videos to R2, provide a Celery worker/dashboard UI, sample true peak VRAM continuously at high frequency, include provider disk/network charges in estimated cost, or automatically grant production approval. A failed instance cleanup is treated as a critical error and must be followed by manual verification in the Vast.ai console.
