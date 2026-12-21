import pytest

from app.gpu.benchmark import _comfyui_url, _max_used_vram_gb


def test_comfyui_url_uses_vast_port_mapping():
    instance = {
        "public_ipaddr": "203.0.113.10",
        "ports": {"8188/tcp": [{"HostIp": "0.0.0.0", "HostPort": "32188"}]},
    }
    assert _comfyui_url(instance, 8188) == "http://203.0.113.10:32188"


def test_comfyui_url_fails_when_port_is_not_exposed():
    with pytest.raises(RuntimeError, match="no reachable public port mapping"):
        _comfyui_url({"public_ipaddr": "203.0.113.10", "ports": {}}, 8188)


def test_peak_vram_metric_converts_bytes_to_gb():
    stats = {
        "devices": [
            {"vram_total": 16 * 1024**3, "vram_free": 6 * 1024**3},
            {"vram_total": 24 * 1024**3, "vram_free": 8 * 1024**3},
        ]
    }
    assert _max_used_vram_gb(stats) == 16.0
