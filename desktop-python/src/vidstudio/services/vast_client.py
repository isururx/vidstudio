from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


VAST_API_BASE = "https://console.vast.ai/api/v0"
VAST_API_V1_BASE = "https://console.vast.ai/api/v1"


class VastAPIError(RuntimeError):
    """Raised when Vast.ai rejects a request or returns unusable data."""


@dataclass(frozen=True)
class ConnectionResult:
    instance_id: int
    instance_status: str
    public_ip: str
    comfyui_url: str
    comfyui_reachable: bool
    comfyui_message: str


def _extract_instance(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        instances = payload.get("instances")
        if isinstance(instances, list):
            if instances and isinstance(instances[0], dict):
                return instances[0]
        # The single-instance endpoint can wrap its object as an "instances" dict.
        # Treating the outer response as the instance loses actual_status/ports.
        if isinstance(instances, dict):
            nested = instances.get("instance")
            if isinstance(nested, dict):
                return nested
            if any(key in instances for key in ("actual_status", "cur_state", "status", "id", "ports")):
                return instances
        if isinstance(payload.get("instance"), dict):
            return payload["instance"]
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    raise VastAPIError("Vast.ai returned an unexpected instance response.")


def _mapped_port(instance: dict[str, Any], internal_port: int) -> int | None:
    ports = instance.get("ports")
    key = f"{internal_port}/tcp"

    # Vast.ai commonly represents mappings as {"8188/tcp": [{"HostPort": "..."}]}.
    if isinstance(ports, dict):
        entries = ports.get(key) or ports.get(str(internal_port)) or []
        if isinstance(entries, dict):
            entries = [entries]
        if isinstance(entries, list) and entries:
            first = entries[0]
            if isinstance(first, dict):
                value = first.get("HostPort") or first.get("host_port") or first.get("port")
                if value is not None:
                    try:
                        return int(value)
                    except (TypeError, ValueError):
                        return None

    # Some API responses expose a flat list of port mapping objects.
    if isinstance(ports, list):
        for entry in ports:
            if not isinstance(entry, dict):
                continue
            container = entry.get("PrivatePort") or entry.get("private_port") or entry.get("container_port")
            protocol = str(entry.get("Type") or entry.get("protocol") or "tcp").lower()
            if str(container) == str(internal_port) and protocol == "tcp":
                value = entry.get("PublicPort") or entry.get("public_port") or entry.get("HostPort")
                try:
                    return int(value)
                except (TypeError, ValueError):
                    return None
    return None


class VastClient:
    def __init__(self, api_key: str, timeout: float = 15.0, caddy_username: str = '', caddy_password: str = '') -> None:
        if not api_key.strip():
            raise ValueError("Vast.ai API key is required.")
        self._api_key = api_key.strip()
        self._timeout = timeout
        self._caddy_username = caddy_username
        self._caddy_password = caddy_password

    def list_running_instances(self) -> list[dict[str, Any]]:
        """List account instances through Vast.ai v1 pagination; return running instances only."""
        rows: list[dict[str, Any]] = []
        params: dict[str, Any] = {"limit": 25}
        headers = {"Authorization": f"Bearer {self._api_key}"}
        while True:
            try:
                response = httpx.get(f"{VAST_API_V1_BASE}/instances/", headers=headers, params=params, timeout=self._timeout)
            except httpx.HTTPError as exc:
                raise VastAPIError(f"Could not list Vast.ai instances: {exc}") from exc
            if response.status_code in (401, 403):
                raise VastAPIError("Vast.ai rejected the API key. Check that it is valid.")
            if response.is_error:
                raise VastAPIError(f"Vast.ai instance listing returned HTTP {response.status_code}.")
            try:
                payload = response.json()
            except ValueError as exc:
                raise VastAPIError("Vast.ai returned invalid JSON while listing instances.") from exc
            page = payload.get("instances") if isinstance(payload, dict) else None
            if not isinstance(page, list):
                raise VastAPIError("Vast.ai returned an unexpected instance-list response.")
            rows.extend(item for item in page if isinstance(item, dict))
            next_token = payload.get("next_token")
            if not next_token:
                break
            params["after_token"] = next_token
        return [item for item in rows if str(item.get("actual_status") or item.get("cur_state") or item.get("status") or "").strip().lower() in {"running", "loaded"}]
    def inspect_instance(self, instance_id: int) -> dict[str, Any]:
        if instance_id <= 0:
            raise ValueError("Instance ID must be a positive number.")

        try:
            response = httpx.get(
                f"{VAST_API_BASE}/instances/{instance_id}/",
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise VastAPIError(f"Could not reach Vast.ai: {exc}") from exc

        if response.status_code in (401, 403):
            raise VastAPIError("Vast.ai rejected the API key. Check that it is valid.")
        if response.status_code == 404:
            raise VastAPIError(f"Vast.ai instance {instance_id} was not found.")
        if response.is_error:
            raise VastAPIError(f"Vast.ai returned HTTP {response.status_code}.")

        try:
            payload = response.json()
        except ValueError as exc:
            raise VastAPIError("Vast.ai returned invalid JSON.") from exc
        instance = _extract_instance(payload)

        returned_id = instance.get("id")
        if returned_id is not None and int(returned_id) != instance_id:
            raise VastAPIError("Vast.ai returned a different instance than requested.")
        return instance

    def connect(self, instance_id: int, comfyui_port: int = 8188, caddy_username: str = '', caddy_password: str = '') -> ConnectionResult:
        # Reuse the v1 account-list endpoint that populated the UI picker.
        # The legacy v0 single-instance response can wrap fields differently,
        # making a running instance appear to have status 'unknown'.
        instances = self.list_running_instances()
        instance = next(
            (item for item in instances if str(item.get('id')) == str(instance_id)),
            None,
        )
        if instance is None:
            raise VastAPIError(
                f'Instance {instance_id} is no longer reported as running. Refresh the instance list.'
            )
        status = str(
            instance.get("actual_status")
            or instance.get("status")
            or instance.get("cur_state")
            or "unknown"
        )
        normalized_status = status.lower()
        if normalized_status not in {"running", "loaded"}:
            raise VastAPIError(
                f"Instance {instance_id} is not running (reported status: {status})."
            )

        public_ip = str(instance.get("public_ipaddr") or instance.get("public_ip") or "").strip()
        if not public_ip:
            raise VastAPIError(
                "Vast.ai did not return a public IP address for this instance."
            )

        public_port = _mapped_port(instance, comfyui_port)
        if public_port is None:
            raise VastAPIError(
                f"No public TCP mapping found for container port {comfyui_port}. "
                "Expose ComfyUI's port in the Vast.ai instance configuration, then retry."
            )

        comfyui_url = f"http://{public_ip}:{public_port}"
        try:
            auth = httpx.BasicAuth(caddy_username, caddy_password) if caddy_username and caddy_password else None
            health = httpx.get(f"{comfyui_url}/system_stats", auth=auth, timeout=8.0)
            if health.is_success:
                return ConnectionResult(
                    instance_id, status, public_ip, comfyui_url, True,
                    "ComfyUI is reachable and returned system statistics.",
                )
            if health.status_code == 401:
                message = (
                    "ComfyUI is running, but the public endpoint is protected by "
                    "Caddy Basic Authentication (HTTP 401). Configure the Caddy "
                    "credentials in VidStudio before retrying."
                )
            elif health.status_code == 403:
                message = (
                    "ComfyUI is running, but the public endpoint denied access "
                    "(HTTP 403). Check the endpoint authentication or access policy."
                )
            else:
                message = f"ComfyUI responded with HTTP {health.status_code}."
            return ConnectionResult(
                instance_id, status, public_ip, comfyui_url, False, message,
            )
        except httpx.HTTPError as exc:
            return ConnectionResult(
                instance_id, status, public_ip, comfyui_url, False,
                f"Instance found and port mapped, but ComfyUI did not respond: {exc}",
            )
