"""FastAPI application factory and middleware for INHERIT."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import backend.app.models  # noqa: F401
from backend.app.ai.providers.factory import build_ai_provider
from backend.app.api.v1.router import api_v1_router
from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import (
    AppError,
    app_error_handler,
    build_error_payload,
    http_exception_handler,
    unhandled_exception_handler,
)
from backend.app.core.logging import configure_logging, request_id_ctx
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import Base
from backend.app.db.session import create_db_engine, create_session_factory
from backend.app.integrations.storage import build_object_storage
from backend.app.security.auth import build_auth_provider
from backend.app.security.uploads import build_malware_scanner


def create_app(
    settings: Settings | None = None,
    *,
    init_sqlite_schema: bool = False,
) -> FastAPI:
    """Construct and configure the INHERIT FastAPI application."""
    cfg = settings or get_settings()
    logger = configure_logging(cfg.inherit_log_level)

    # Fail closed at startup on unsafe staging/production defaults.
    build_auth_provider(cfg)
    build_object_storage(cfg)
    build_ai_provider(cfg)
    if cfg.inherit_env in {"staging", "production"} and cfg.database_url.startswith("sqlite"):
        raise RuntimeError(
            "SQLite database_url is forbidden in staging and production environments."
        )
    build_malware_scanner(cfg)

    engine = create_db_engine(cfg.database_url, settings=cfg)
    if init_sqlite_schema and cfg.database_url.startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)

    app = FastAPI(
        title="INHERIT API",
        version="0.2.0",
        description="AI-powered project knowledge continuity and team handover platform",
    )
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    rate_buckets: dict[str, deque[float]] = defaultdict(deque)
    if cfg.inherit_env == "test":
        rate_limit = 2000
    elif cfg.inherit_env == "development":
        rate_limit = 300
    else:
        rate_limit = 120

    @app.middleware("http")
    async def request_context_and_rate_limit(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request_id_ctx.set(req_id)

        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        bucket = rate_buckets[client_ip]
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= rate_limit:
            metrics_registry.increment("http_rate_limited_total")
            logger.warning(
                "http_rate_limited",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": 429,
                    }
                },
            )
            request_id_ctx.set(None)
            return JSONResponse(
                status_code=429,
                content=build_error_payload("rate_limited", "Too many requests."),
                headers={"X-Request-ID": req_id},
            )
        bucket.append(now)

        start = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            metrics_registry.increment("http_requests_total")
            metrics_registry.observe_latency_ms(duration_ms)
            if response.status_code == 401:
                metrics_registry.increment("auth_failures_total")
            elif response.status_code >= 500:
                metrics_registry.increment("http_5xx_total")
            response.headers["X-Request-ID"] = req_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            logger.info(
                "http_request",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": response.status_code,
                        "duration_ms": duration_ms,
                    }
                },
            )
            return response
        finally:
            request_id_ctx.set(None)

    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.include_router(api_v1_router)

    return app


app = create_app(init_sqlite_schema=True)
