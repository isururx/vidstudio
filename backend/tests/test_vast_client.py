from app.gpu.vast_client import VastClient


def test_normalize_offer_converts_memory_units():
    row = {'id': 123, 'gpu_name': 'RTX 3090', 'gpu_ram': 24576, 'cpu_ram': 65536, 'disk_space': 200, 'dph_total': 0.22, 'reliability': 0.99}
    result = VastClient._normalize_offer(row)
    assert result.offer_id == 123
    assert result.gpu_vram_gb == 24
    assert result.system_ram_gb == 64
    assert result.disk_gb == 200
    assert result.dph_total == 0.22
