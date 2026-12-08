"""Factory selecting the configured AIProvider safely."""

from __future__ import annotations

from backend.app.ai.providers.base import AIProvider
from backend.app.ai.providers.bharatcode_dev import BharatCodeDevProvider
from backend.app.ai.providers.mock_provider import MockAIProvider
from backend.app.core.config import Settings, get_settings


def build_ai_provider(settings: Settings | None = None) -> AIProvider:
    """Return configured AIProvider (defaults to deterministic MockAIProvider)."""
    cfg = settings or get_settings()
    if cfg.ai_provider_mode == "dev_bharatcode":
        return BharatCodeDevProvider(cfg)
    return MockAIProvider()
