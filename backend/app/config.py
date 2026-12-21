from functools import lru_cache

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

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(',') if x.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
