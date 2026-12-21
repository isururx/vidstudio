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
