import asyncio
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.gpu.vast_client import VastClient


class BenchmarkError(RuntimeError):
    pass


def _comfyui_url(instance: dict[str, Any], port: int) -> str:
    public_ip = instance.get("public_ipaddr") or instance.get("ip")
    port_map = instance.get("ports") or {}
    entries = port_map.get(f"{port}/tcp") or port_map.get(str(port)) or []
    if isinstance(entries, dict):
        entries = [entries]
    host_port = None
    if entries and isinstance(entries[0], dict):
        host_port = entries[0].get("HostPort") or entries[0].get("host_port")
    if not public_ip or not host_port:
        raise BenchmarkError(
            f"Vast instance has no reachable public port mapping for ComfyUI port {port}. "
            "Ensure the template exposes this port and the instance request maps it."
        )
    return f"http://{public_ip}:{host_port}"


def _current_month_spend(db_path: Path) -> float:
    if not db_path.exists():
        return 0.0
    month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")
    with sqlite3.connect(db_path) as connection:
        try:
            row = connection.execute(
                "SELECT COALESCE(SUM(estimated_cost_usd), 0) FROM gpu_benchmarks "
                "WHERE created_at LIKE ?",
                (f"{month_prefix}%",),
            ).fetchone()
        except sqlite3.OperationalError:
            return 0.0
    return float(row[0] or 0.0)


def _save_result(db_path: Path, record: dict[str, Any]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS gpu_benchmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                offer_id INTEGER NOT NULL,
                instance_id INTEGER,
                gpu_name TEXT NOT NULL,
                hourly_rate_usd REAL NOT NULL,
                estimated_cost_usd REAL NOT NULL,
                wall_seconds REAL,
                peak_vram_used_gb REAL,
                status TEXT NOT NULL,
                details_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO gpu_benchmarks (
                created_at, offer_id, instance_id, gpu_name, hourly_rate_usd,
                estimated_cost_usd, wall_seconds, peak_vram_used_gb, status, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["created_at"], record["offer_id"], record.get("instance_id"),
                record["gpu_name"], record["hourly_rate_usd"], record["estimated_cost_usd"],
                record.get("wall_seconds"), record.get("peak_vram_used_gb"),
                record["status"], json.dumps(record, default=str),
            ),
        )


def _max_used_vram_gb(stats: dict[str, Any]) -> float | None:
    values = []
    for device in stats.get("devices", []):
        total = device.get("vram_total")
        free = device.get("vram_free")
        if isinstance(total, (int, float)) and isinstance(free, (int, float)):
            values.append(max(0.0, total - free) / (1024 ** 3))
    return max(values) if values else None


async def _wait_for_instance(client: VastClient, instance_id: int, timeout: int, poll: int):
    deadline = time.monotonic() + timeout
    terminal = {"exited", "unknown", "offline", "error"}
    while time.monotonic() < deadline:
        instance = await client.get_instance(instance_id)
        status = str(instance.get("actual_status") or instance.get("cur_state") or "").lower()
        if status == "running":
            return instance
        if status in terminal:
            raise BenchmarkError(
                f"Vast instance {instance_id} entered terminal state '{status}'."
            )
        await asyncio.sleep(poll)
    raise BenchmarkError(f"Vast instance {instance_id} did not become ready within {timeout}s.")


async def _wait_for_comfyui(base_url: str, timeout: int, poll: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = "not reachable"
    async with httpx.AsyncClient(timeout=10) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(f"{base_url}/system_stats")
                if response.is_success:
                    return response.json()
                last_error = f"HTTP {response.status_code}"
            except (httpx.HTTPError, ValueError) as exc:
                last_error = str(exc)
            await asyncio.sleep(poll)
    raise BenchmarkError(f"ComfyUI did not become ready: {last_error}")


async def _run_comfy_workflow(
    base_url: str,
    workflow: dict[str, Any],
    max_runtime_seconds: int,
    poll_seconds: int,
) -> tuple[float, float | None, dict[str, Any]]:
    started = time.monotonic()
    deadline = started + max_runtime_seconds
    peak_vram = None
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(f"{base_url}/prompt", json={"prompt": workflow})
        if response.status_code >= 400:
            raise BenchmarkError(f"ComfyUI rejected benchmark workflow: {response.text[:1000]}")
        payload = response.json()
        prompt_id = payload.get("prompt_id")
        if not prompt_id:
            raise BenchmarkError(f"ComfyUI did not return prompt_id: {payload}")

        while time.monotonic() < deadline:
            try:
                stats_response = await client.get(f"{base_url}/system_stats")
                if stats_response.is_success:
                    used = _max_used_vram_gb(stats_response.json())
                    if used is not None:
                        peak_vram = max(peak_vram or 0.0, used)
            except (httpx.HTTPError, ValueError):
                pass

            history_response = await client.get(f"{base_url}/history/{prompt_id}")
            if history_response.is_success:
                history = history_response.json()
                entry = history.get(prompt_id) if isinstance(history, dict) else None
                if entry:
                    status = entry.get("status", {})
                    status_str = str(status.get("status_str", "")).lower() if isinstance(status, dict) else ""
                    if status_str == "success" or entry.get("outputs"):
                        return time.monotonic() - started, peak_vram, {
                            "prompt_id": prompt_id,
                            "outputs": entry.get("outputs", {}),
                            "status": status,
                        }
                    if status_str in {"error", "failed"}:
                        raise BenchmarkError(f"ComfyUI workflow failed: {status}")
            await asyncio.sleep(poll_seconds)
    raise BenchmarkError(
        f"ComfyUI benchmark exceeded the {max_runtime_seconds}s execution limit."
    )


async def run_benchmark(
    settings: Settings,
    *,
    offer_id: int,
    workflow_path: str,
) -> dict[str, Any]:
    """Rent one preconfigured ComfyUI/LTX template, run one workflow, and destroy it."""
    workflow_file = Path(workflow_path)
    if not workflow_file.is_file():
        raise BenchmarkError(f"Benchmark workflow file not found: {workflow_file}")
    try:
        workflow = json.loads(workflow_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchmarkError(f"Could not read API-format workflow JSON: {exc}") from exc
    if not isinstance(workflow, dict) or not workflow:
        raise BenchmarkError("Workflow must be a non-empty ComfyUI API-format JSON object.")

    if not settings.benchmark_template_hash and not settings.benchmark_image:
        raise BenchmarkError(
            "Configure BENCHMARK_TEMPLATE_HASH (recommended) or BENCHMARK_IMAGE. "
            "The template/image must already contain ComfyUI, LTX-2.5, and required custom nodes."
        )

    client = VastClient(
        api_key=settings.vast_api_key.get_secret_value(),
        base_url=settings.vast_api_base_url,
    )
    offers = await client.search_offers(limit=500)
    offer = next((item for item in offers if item.offer_id == offer_id), None)
    if offer is None:
        raise BenchmarkError(f"Offer {offer_id} is no longer available in the verified/rentable search.")
    if offer.dph_total > settings.benchmark_hourly_cap_usd:
        raise BenchmarkError(
            f"Offer costs ${offer.dph_total:.3f}/hr, above benchmark cap "
            f"${settings.benchmark_hourly_cap_usd:.3f}/hr."
        )
    max_runtime_seconds = settings.benchmark_max_runtime_minutes * 60
    # Reserve the worst-case configured startup window plus workflow runtime.
    projected_seconds = max_runtime_seconds + settings.benchmark_startup_timeout_seconds
    projected_cost = offer.dph_total * (projected_seconds / 3600)
    if projected_cost > settings.benchmark_max_spend_usd:
        raise BenchmarkError(
            f"Runtime cap projects ${projected_cost:.3f}, above benchmark spend cap "
            f"${settings.benchmark_max_spend_usd:.2f}. Reduce runtime or raise the cap."
        )
    month_spend = _current_month_spend(settings.benchmark_db_path)
    if month_spend + projected_cost > settings.max_monthly_gpu_budget_usd:
        raise BenchmarkError(
            f"Monthly benchmark budget would be exceeded: already recorded "
            f"${month_spend:.3f}, projected additional ${projected_cost:.3f}, "
            f"monthly cap ${settings.max_monthly_gpu_budget_usd:.2f}."
        )

    instance_id = None
    created_at = datetime.now(timezone.utc).isoformat()
    started_at = time.monotonic()
    record: dict[str, Any] = {
        "created_at": created_at,
        "offer_id": offer.offer_id,
        "instance_id": None,
        "gpu_name": offer.gpu_name,
        "hourly_rate_usd": offer.dph_total,
        "estimated_cost_usd": 0.0,
        "wall_seconds": None,
        "peak_vram_used_gb": None,
        "status": "starting",
    }
    try:
        instance_id = await client.create_instance(
            offer_id,
            disk_gb=settings.benchmark_disk_gb,
            template_hash=settings.benchmark_template_hash,
            image=settings.benchmark_image,
            port=settings.benchmark_comfyui_port,
        )
        record["instance_id"] = instance_id
        instance = await _wait_for_instance(
            client, instance_id, settings.benchmark_startup_timeout_seconds,
            settings.benchmark_poll_seconds,
        )
        comfy_url = _comfyui_url(instance, settings.benchmark_comfyui_port)
        await _wait_for_comfyui(
            comfy_url, settings.benchmark_startup_timeout_seconds,
            settings.benchmark_poll_seconds,
        )
        wall_seconds, peak_vram, output = await _run_comfy_workflow(
            comfy_url, workflow, max_runtime_seconds, settings.benchmark_poll_seconds,
        )
        record.update({
            "status": "passed",
            "wall_seconds": wall_seconds,
            "peak_vram_used_gb": peak_vram,
            "workflow_path": str(workflow_file),
            "comfyui_url": comfy_url,
            "workflow_result": output,
        })
        return record
    except Exception as exc:
        record["status"] = "failed"
        record["error"] = str(exc)
        raise
    finally:
        record["estimated_cost_usd"] = offer.dph_total * (
            max(0.0, time.monotonic() - started_at) / 3600
        )
        cleanup_error_message = None
        if instance_id is not None:
            try:
                await client.destroy_instance(instance_id)
                record["instance_destroyed"] = True
            except Exception as cleanup_error:
                record["instance_destroyed"] = False
                cleanup_error_message = str(cleanup_error)
                record["cleanup_error"] = cleanup_error_message
        _save_result(settings.benchmark_db_path, record)
        if cleanup_error_message:
            raise BenchmarkError(
                f"CRITICAL: benchmark instance {instance_id} could not be destroyed. "
                f"Destroy it manually in the Vast.ai console. Details: {cleanup_error_message}"
            )
