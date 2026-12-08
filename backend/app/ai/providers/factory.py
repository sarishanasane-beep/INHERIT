"""Factory selecting the configured AIProvider safely."""

from __future__ import annotations

from backend.app.ai.providers.base import AIProvider
from backend.app.ai.providers.bharatcode_dev import BharatCodeDevProvider
from backend.app.ai.providers.mock_provider import MockAIProvider
from backend.app.core.config import Settings, get_settings


def build_ai_provider(settings: Settings | None = None) -> AIProvider:
    """Return configured AIProvider without silent mock fallback in staging/production."""
    cfg = settings or get_settings()
    if cfg.ai_provider_mode == "dev_bharatcode":
        return BharatCodeDevProvider(cfg)
    if cfg.inherit_env == "production":
        raise RuntimeError("MockAIProvider is forbidden in production environments.")
    if cfg.inherit_env == "staging" and not cfg.allow_staging_mock_ai:
        raise RuntimeError(
            "MockAIProvider cannot silently run in staging; configure an approved AI provider "
            "or explicitly set ALLOW_STAGING_MOCK_AI=true for non-AI staging tests."
        )
    return MockAIProvider()
