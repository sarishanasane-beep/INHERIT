# INHERIT — Observability and Error Handling (Workstream M)

## 1. Health & Readiness Endpoints
- `GET /api/v1/health`: Lightweight liveness probe (`{"status": "ok", "service": "inherit-api"}`).
- `GET /api/v1/ready`: Dependency readiness probe returning:
  - `app_alive`
  - `database_available` (`SELECT 1` check; returns `503` if DB is unreachable)
  - `worker_mode` (`in_repo_tenant_runner`)
  - `ai_provider` (`mock_ready` | `dev_bharatcode_configured` | `unavailable_or_unconfigured`) — an unconfigured optional AI provider does **not** fail core readiness (`200`).

## 2. Structured Logging & Error Sanitization
- `backend/app/core/logging.py` formats single-line JSON logs with `timestamp`, `level`, `service`, `request_id`, and `organization_id`, automatically redacting keys matching `secret`, `password`, `token`, `api_key`, or `authorization`.
- `backend/app/main.py` wraps request handling in `try ... finally: request_id_ctx.set(None)` and attaches `X-Request-ID`, `X-Content-Type-Options: nosniff`, and `X-Frame-Options: DENY`.
- `backend/app/core/errors.py` translates domain and unhandled exceptions into sanitized JSON envelopes (`{"error": {"code", "message", "request_id"}}`) without exposing stack traces, credentials, or local filesystem paths.
