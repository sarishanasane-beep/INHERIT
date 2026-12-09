# INHERIT — Staging Observability, Logging & Alerting

## 1. Structured JSON Logging & Redaction Audit

- **Implementation:** [logging.py](file:///D:/Projects/INHERIT/backend/app/core/logging.py) (`StructuredJsonFormatter`, `redact_sensitive`)
- **Fields Emitted Safely:**
  - `timestamp` (UTC ISO-8601), `level`, `service` (configurable via `INHERIT_SERVICE_NAME`, e.g. `inherit-backend` vs `inherit-worker`), `logger`, `message`
  - `request_id` (`request_id_ctx`), `organization_id` (`org_id_ctx` where tenant context is bound)
  - HTTP `method`, `path`, `status_code`, `duration_ms` ([main.py](file:///D:/Projects/INHERIT/backend/app/main.py))
  - Worker `job_id`, `project_id`, `job_type`, `attempt`, `status`, `error_category` ([runner.py](file:///D:/Projects/INHERIT/worker/runner.py))
- **Recursive Secret/PII Exclusion:**
  - `redact_sensitive` recursively sanitizes nested dicts and lists for keys matching `secret`, `password`, `token`, `api_key`, `signature`, `signed_url`, `dsn`, `authorization`, `database_url`, `download_url`, `upload_url`.
  - Document contents, raw AI prompts/completions, signed S3 URLs, DB DSNs, and bearer JWTs are **never logged**.

---

## 2. Health, Readiness & Aggregate Operational Metrics

- **`GET /api/v1/health`** — Lightweight container liveness probe (`{"status": "ok"}`).
- **`GET /api/v1/ready`** — DB connectivity check (`SELECT 1`), worker mode, and AI provider readiness; returns `503` if PostgreSQL is unreachable.
- **`GET /api/v1/metrics`** ([metrics.py](file:///D:/Projects/INHERIT/backend/app/core/metrics.py), [core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py)) — **Protected endpoint** requiring EITHER:
  1. `X-Metrics-Token` (or `Authorization: Bearer <token>`) matching `METRICS_AUTH_TOKEN` via constant-time `hmac.compare_digest`, **OR**
  2. An authenticated `User` whose `User.external_subject` (`f"{issuer}|{sub}"` in OIDC mode) is explicitly listed in `METRICS_OPERATOR_SUBJECTS`.
  Anonymous callers receive HTTP `401` and ordinary project/organization members receive HTTP `403`. Returns aggregate counters with **zero tenant IDs, emails, or secrets**:
  - `http_requests_total`, `http_5xx_total`, `http_latency_avg_ms`
  - `http_rate_limited_total`, `auth_failures_total`
  - `db_readiness_failures_total`, `storage_errors_total`
  - `malware_scans_clean_total`, `malware_detections_total`, `malware_scan_failures_total`
  - `worker_jobs_succeeded_total`, `worker_jobs_failed_total`, `ai_tokens_recorded_total`

---

## 3. Recommended Staging Drain & Alert Thresholds

1. Configure platform JSON stdout log drain (Render/Railway log streams or Datadog/Better Stack) parsing JSON lines directly.
2. Alert conditions for private staging:
   - `/api/v1/ready` fails consecutively (`>= 2` checks -> page/notify developer)
   - `http_5xx_total` spike (`> 5%` over 5 minutes)
   - Any `malware_detections_total > 0` or sustained `malware_scan_failures_total > 0`
   - Worker job failure spike (`worker_jobs_failed_total` rising without recovery)
   - Sustained `401` (`auth_failures_total`) or `429` (`http_rate_limited_total`) bursts indicating IdP misconfiguration or abuse
