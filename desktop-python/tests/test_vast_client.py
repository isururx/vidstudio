from unittest.mock import Mock, patch

import httpx
import pytest

from vidstudio.services.vast_client import (
    VastAPIError,
    VastClient,
    _mapped_port,
)


def test_extracts_comfyui_host_port_from_vast_mapping():
    instance = {
        "ports": {"8188/tcp": [{"HostPort": "32145", "HostIp": "0.0.0.0"}]}
    }
    assert _mapped_port(instance, 8188) == 32145


def test_returns_none_when_comfyui_port_is_not_exposed():
    assert _mapped_port({"ports": {"22/tcp": [{"HostPort": "2222"}]}}, 8188) is None


@patch("vidstudio.services.vast_client.httpx.get")
def test_inspect_instance_uses_bearer_auth(mock_get):
    mock_get.return_value = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {"id": 123, "actual_status": "running"},
    )
    instance = VastClient("test-key").inspect_instance(123)
    assert instance["id"] == 123
    assert mock_get.call_args.kwargs["headers"]["Authorization"] == "Bearer test-key"


@patch("vidstudio.services.vast_client.httpx.get")
def test_rejects_invalid_api_key(mock_get):
    mock_get.return_value = Mock(status_code=401, is_error=True)
    with pytest.raises(VastAPIError, match="API key"):
        VastClient("bad-key").inspect_instance(123)


@patch("vidstudio.services.vast_client.httpx.get")
def test_rejects_non_running_instance(mock_get):
    mock_get.return_value = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {"id": 123, "actual_status": "stopped"},
    )
    with pytest.raises(VastAPIError, match="not running"):
        VastClient("key").connect(123)
