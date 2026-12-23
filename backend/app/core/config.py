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

    # Database pool & PostgreSQL timeout hardening
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=120)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86400)
    db_connect_timeout_seconds: int = Field(default=10, ge=1, le=60)
    db_statement_timeout_ms: int = Field(default=15000, ge=100, le=300000)

    # Object storage (local for dev/test only; s3 required in staging/production)
    storage_backend: Literal["local", "s3", "s3_stub"] = "local"
    local_storage_root: str = "./local_storage"
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_endpoint_url: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_kms_key_id: str = ""
    s3_use_ssl: bool = True
    s3_signed_url_expiry_seconds: int = Field(default=120, ge=30, le=300)

    # Malware scanning (dev_noop for local dev/test only; clamav required in staging/prod)
    malware_scanner_mode: Literal["dev_noop", "clamav"] = "dev_noop"
    clamav_host: str = ""
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    clamav_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)
    clamav_max_concurrent_scans: int = Field(default=2, ge=1, le=32)
    clamav_queue_wait_seconds: float = Field(default=2.0, gt=0.0, le=30.0)
    allow_dev_noop_scanner_in_test: bool = True

    # Background worker polling interval (tune higher on cross-region managed DBs)
    worker_poll_interval_seconds: float = Field(default=2.0, ge=0.1, le=300.0)
    auto_dispatch_ingestion_in_api: bool = True
    auto_dispatch_github_sync_in_api: bool = True
    max_parse_pages: int = Field(default=200, ge=1, le=2000)
    max_extracted_chars: int = Field(default=500_000, ge=1000, le=2_000_000)
    parse_timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)

    # Bounded public GitHub Contribution Intelligence sync controls
    github_api_base_url: str = "https://api.github.com"
    github_sync_max_commits: int = Field(default=20, ge=1, le=100)
    github_sync_max_pulls: int = Field(default=15, ge=1, le=50)
    github_sync_max_files_per_commit: int = Field(default=40, ge=1, le=200)
    github_sync_max_diff_bytes_per_file: int = Field(default=8_192, ge=256, le=65_536)
    github_sync_max_total_bytes: int = Field(default=1_500_000, ge=8_192, le=5_000_000)
    github_sync_max_api_requests: int = Field(default=45, ge=5, le=200)
    github_sync_max_duration_seconds: float = Field(default=20.0, gt=0.5, le=120.0)
    github_sync_http_timeout_seconds: float = Field(default=10.0, gt=0.5, le=30.0)

    ai_provider_mode: Literal["mock", "dev_bharatcode"] = "mock"
    allow_dev_ai_provider: bool = False
    allow_staging_mock_ai: bool = False
    bharatcode_api_key: str = ""
    bharatcode_base_url: str = ""
    bharatcode_model: str = ""
    ai_daily_token_limit_per_org: int = Field(default=100_000, gt=0)

    # Protected operational metrics authorization (dedicated token or allowlisted operator subjects)
    metrics_auth_token: str = ""
    metrics_operator_subjects: str = ""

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
