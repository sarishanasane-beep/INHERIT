"""Structured JSON logging with secret-redaction safeguards."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
org_id_ctx: ContextVar[str | None] = ContextVar("organization_id", default=None)

_SENSITIVE_KEYS = {
    "password",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "secret",
    "authorization",
    "bharatcode_api_key",
    "auth_jwt_secret",
    "metrics_auth_token",
    "database_url",
    "test_database_url",
    "signed_url",
    "download_url",
    "upload_url",
    "aws_secret_access_key",
}


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return redact_sensitive(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def redact_sensitive(data: dict[str, Any]) -> dict[str, Any]:
    """Return a deep-sanitized copy with sensitive keys and nested dicts redacted."""
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        lowered = key.lower()
        if lowered in _SENSITIVE_KEYS or any(
            marker in lowered
            for marker in ("secret", "password", "token", "api_key", "signature", "signed_url", "dsn")
        ):
            sanitized[key] = "[REDACTED]"
        else:
            sanitized[key] = _redact_value(value)
    return sanitized


class StructuredJsonFormatter(logging.Formatter):
    """Format log records as single-line JSON without leaking secrets."""

    def format(self, record: logging.LogRecord) -> str:
        import os

        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": os.getenv("INHERIT_SERVICE_NAME", "inherit-backend"),
            "logger": record.name,
            "message": record.getMessage(),
        }
        req_id = request_id_ctx.get()
        if req_id:
            payload["request_id"] = req_id
        org_id = org_id_ctx.get()
        if org_id:
            payload["organization_id"] = org_id
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(redact_sensitive(extra))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure root structured logger once."""
    logger = logging.getLogger("inherit")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger
