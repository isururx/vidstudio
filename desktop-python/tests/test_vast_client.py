from unittest.mock import Mock, patch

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
        json=lambda: {"instances": [{"id": 123, "actual_status": "stopped"}], "next_token": None},
    )
    with pytest.raises(VastAPIError, match="no longer reported as running"):
        VastClient("key").connect(123)


@patch("vidstudio.services.vast_client.httpx.get")
def test_connect_resolves_public_port_and_checks_comfyui(mock_get):
    instance_response = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {
            "id": 123,
            "actual_status": "running",
            "public_ipaddr": "203.0.113.10",
            "ports": {"8188/tcp": [{"HostPort": "32145"}]},
        },
    )
    comfy_response = Mock(status_code=200, is_success=True)
    mock_get.side_effect = [instance_response, comfy_response]

    result = VastClient("test-key").connect(123)

    assert result.comfyui_url == "http://203.0.113.10:32145"
    assert result.comfyui_reachable is True
    assert mock_get.call_args_list[1].args[0] == "http://203.0.113.10:32145/system_stats"


@patch("vidstudio.services.vast_client.httpx.get")
def test_connect_explains_missing_comfyui_port_mapping(mock_get):
    mock_get.return_value = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {
            "id": 123,
            "actual_status": "running",
            "public_ipaddr": "203.0.113.10",
            "ports": {"22/tcp": [{"HostPort": "2222"}]},
        },
    )
    with pytest.raises(VastAPIError, match="No public TCP mapping"):
        VastClient("test-key").connect(123)



@patch("vidstudio.services.vast_client.httpx.get")
def test_connect_extracts_instance_from_instances_dict_wrapper(mock_get):
    instance = {
        "id": 68118785,
        "actual_status": "running",
        "cur_state": "running",
        "public_ipaddr": "194.126.112.19",
        "ports": {"8188/tcp": [{"HostPort": "17744"}]},
    }
    instance_response = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {"instances": [instance], "next_token": None},
    )
    comfy_response = Mock(status_code=200, is_success=True)
    mock_get.side_effect = [instance_response, comfy_response]

    result = VastClient("test-key").connect(68118785)

    assert result.instance_status == "running"
    assert result.comfyui_url == "http://194.126.112.19:17744"
    assert result.comfyui_reachable is True


@patch("vidstudio.services.vast_client.httpx.get")
def test_connect_reports_caddy_basic_auth_requirement(mock_get):
    instance_response = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {
            "instances": {
                "id": 68118785,
                "actual_status": "running",
                "public_ipaddr": "194.126.112.19",
                "ports": {"8188/tcp": [{"HostPort": "17744"}]},
            }
        },
    )
    comfy_response = Mock(status_code=401, is_success=False)
    mock_get.side_effect = [instance_response, comfy_response]

    result = VastClient("test-key").connect(68118785)

    assert result.instance_status == "running"
    assert result.comfyui_reachable is False
    assert "Caddy Basic Authentication" in result.comfyui_message


@patch("vidstudio.services.vast_client.httpx.get")
def test_lists_running_instances_using_paginated_v1_api(mock_get):
    first = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {
            "instances": [
                {"id": 11, "actual_status": "running", "label": "Comfy GPU"},
                {"id": 12, "actual_status": "stopped", "label": "Old GPU"},
            ],
            "next_token": "page-two",
        },
    )
    second = Mock(
        status_code=200,
        is_error=False,
        json=lambda: {
            "instances": [{"id": 13, "cur_state": "running", "label": "Second GPU"}],
            "next_token": None,
        },
    )
    mock_get.side_effect = [first, second]

    result = VastClient("test-key").list_running_instances()

    assert [item["id"] for item in result] == [11, 13]
    assert mock_get.call_args_list[0].args[0].endswith("/api/v1/instances/")
    assert mock_get.call_args_list[1].kwargs["params"]["after_token"] == "page-two"
    assert mock_get.call_args_list[0].kwargs["headers"]["Authorization"] == "Bearer test-key"

@patch('vidstudio.services.vast_client.httpx.get')
def test_connect_sends_caddy_basic_auth_when_credentials_are_supplied(mock_get):
    instance_response = Mock(status_code=200, is_error=False, json=lambda: {
        'instances': [{
            'id': 68118785,
            'actual_status': 'running',
            'public_ipaddr': '194.126.112.19',
            'ports': {'8188/tcp': [{'HostPort': '17744'}]},
        }],
        'next_token': None,
    })
    comfy_response = Mock(status_code=200, is_success=True)
    mock_get.side_effect = [instance_response, comfy_response]

    result = VastClient('test-key').connect(
        68118785, caddy_username='vidstudio', caddy_password='secret'
    )

    assert result.comfyui_reachable is True
    auth = mock_get.call_args_list[1].kwargs['auth']
    assert auth == ('vidstudio', 'secret') or getattr(auth, '_auth', None) == b'vidstudio:secret'
