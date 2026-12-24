from app.gpu.provisioning_store import InstanceProvisioningStore, ProvisioningError


def test_provisioning_store_tracks_lifecycle(tmp_path):
    store = InstanceProvisioningStore(tmp_path / "gpu.sqlite3", timeout_seconds=360)
    created = store.create(123)
    assert created["status"] == "queued"
    assert created["progress"] == 0

    running = store.update(
        created["session_id"], status="running", stage="creating_instance",
        progress=25, instance_id=987, details={"offer_download_mbps": 850},
    )
    assert running["instance_id"] == 987
    assert running["details"]["offer_download_mbps"] == 850

    ready = store.update(
        created["session_id"], status="ready", stage="ready", progress=100,
        details={"comfyui": "ready"},
    )
    assert ready["status"] == "ready"
    assert ready["details"]["comfyui"] == "ready"
    assert store.latest_ready()["session_id"] == created["session_id"]


def test_provisioning_store_rejects_unknown_session(tmp_path):
    store = InstanceProvisioningStore(tmp_path / "gpu.sqlite3")
    try:
        store.get("missing")
    except ProvisioningError:
        pass
    else:
        raise AssertionError("Expected ProvisioningError")
