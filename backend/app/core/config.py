"""Application configuration for INHERIT backend and worker."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-backed runtime settings with safe development defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    inherit_env: Literal["development", "test", "staging", "production"] = "development"
    inherit_log_level: str = "INFO"
    inherit_cors_origins: str = "http://localhost:5173"

    database_url: str = "sqlite:///./inherit_dev.db"
    test_postgres_url: str = ""

    auth_provider_mode: Literal["dev_jwt", "oidc_jwks"] = "dev_jwt"
    auth_jwt_secret: str = ""
    auth_jwks_url: str = ""
    auth_issuer: str = ""
    auth_audience: str = ""

    storage_backend: Literal["local", "s3_stub"] = "local"
    local_storage_root: str = "./local_storage"
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)

    ai_provider_mode: Literal["mock", "dev_bharatcode"] = "mock"
    allow_dev_ai_provider: bool = False
    allow_staging_mock_ai: bool = False
    bharatcode_api_key: str = ""
    bharatcode_base_url: str = ""
    bharatcode_model: str = ""
    ai_daily_token_limit_per_org: int = Field(default=100_000, gt=0)

    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins cleanly."""
        return [
            origin.strip()
            for origin in self.inherit_cors_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
