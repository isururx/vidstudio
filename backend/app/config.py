from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    app_env: str = 'development'
    vast_api_key: SecretStr = SecretStr('')
    vast_api_base_url: str = 'https://console.vast.ai/api/v0'
    max_monthly_gpu_budget_usd: float = Field(default=1000000000000.0, ge=0)
    max_gpu_hourly_rate_usd: float = Field(default=0.50, ge=0)
    min_production_vram_gb: int = Field(default=32, ge=1)
    min_system_ram_gb: int = Field(default=32, ge=1)
    min_disk_gb: int = Field(default=150, ge=1)
    cors_origins: str = 'http://localhost:5173'

    # Redis broker/result backend for the production worker.
    redis_url: str = 'redis://localhost:6379/0'

    # Production GPU batch orchestration (no instance is created until a batch is run).
    gpu_template_hash: str = ''
    gpu_image: str = ''
    gpu_disk_gb: int = Field(default=150, ge=20)
    gpu_hourly_rate_cap_usd: float = Field(default=0.50, ge=0)
    gpu_session_database_path: str = 'data/gpu_sessions_reset.sqlite3'
    # Vast.ai offer discovery protection: max 10 searches / 1,000 rows per day.
    vast_search_database_path: str = 'data/vast_search_reset.sqlite3'
    vast_search_daily_limit: int = Field(default=100, ge=1, le=100)
    vast_search_daily_row_limit: int = Field(default=10000, ge=100, le=10000)
    vast_search_cache_ttl_seconds: int = Field(default=1800, ge=60, le=3600)
    gpu_idle_timeout_seconds: int = Field(default=300, ge=30, le=3600)
    gpu_session_timezone: str = 'Asia/Colombo'
    gpu_daily_cutoff_time: str = '23:15'
    comfyui_port: int = Field(default=8188, ge=1, le=65535)
    comfyui_http_timeout_seconds: float = Field(default=300, gt=0)
    comfyui_startup_timeout_seconds: int = Field(default=900, ge=30, le=3600)
    comfyui_poll_seconds: int = Field(default=5, ge=1, le=60)
    comfyui_download_max_bytes: int = Field(default=2147483648, ge=1)
    gpu_ssh_username: str = 'root'
    gpu_comfyui_directory: str = '/workspace/ComfyUI'
    gpu_ssh_private_key_path: str = ''
    gpu_model_download_timeout_seconds: int = Field(default=3600, ge=300, le=7200)
    hf_token: SecretStr = SecretStr('')
    r2_presigned_url_expiry_seconds: int = Field(default=3600, ge=60, le=86400)

    # Cloudflare R2 S3-compatible credentials.
    r2_account_id: str = ''
    r2_access_key_id: SecretStr = SecretStr('')
    r2_secret_access_key: SecretStr = SecretStr('')
    r2_bucket: str = ''

    # Output receiver is reachable only over the configured private Tailscale network.
    transfer_token: SecretStr = SecretStr('')
    transfer_output_dir: str = 'outputs'
    transfer_max_file_mb: int = Field(default=2048, ge=1, le=20000)

    # Benchmarking is opt-in. A Vast template must already contain ComfyUI,
    # the required LTX model files, and custom nodes for the selected workflow.
    benchmark_template_hash: str = ''
    benchmark_image: str = ''
    benchmark_disk_gb: int = Field(default=150, ge=20)
    benchmark_hourly_cap_usd: float = Field(default=0.25, ge=0)
    benchmark_max_spend_usd: float = Field(default=0.50, ge=0)
    benchmark_max_runtime_minutes: int = Field(default=20, ge=1, le=180)
    benchmark_comfyui_port: int = Field(default=8188, ge=1, le=65535)
    benchmark_workflow_path: str = 'workflows/ltx_benchmark_api.json'
    benchmark_database_path: str = 'data/benchmarks.sqlite3'
    benchmark_poll_seconds: int = Field(default=5, ge=1, le=30)
    benchmark_startup_timeout_seconds: int = Field(default=600, ge=30, le=1800)

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(',') if x.strip()]

    @property
    def benchmark_db_path(self) -> Path:
        return Path(self.benchmark_database_path)


@lru_cache
def get_settings() -> Settings:
    return Settings()
