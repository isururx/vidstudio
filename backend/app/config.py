from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    app_env: str = 'development'
    vast_api_key: SecretStr = SecretStr('')
    vast_api_base_url: str = 'https://console.vast.ai/api/v0'
    max_monthly_gpu_budget_usd: float = Field(default=15.0, ge=0)
    max_gpu_hourly_rate_usd: float = Field(default=0.50, ge=0)
    min_production_vram_gb: int = Field(default=32, ge=1)
    min_system_ram_gb: int = Field(default=32, ge=1)
    min_disk_gb: int = Field(default=150, ge=1)
    cors_origins: str = 'http://localhost:5173'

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
