# INHERIT — Staging Environment Variables & Configuration Matrix

> Keep all secrets exclusively in the hosting platform's protected secret manager or GitHub Environment `staging`. **Never** commit `.env` files, embed real tokens in documentation, or place secrets in frontend `VITE_*` variables.

---

## 1. Backend & Worker Environment Variables

| Variable | Secret? | Required in Staging? | Default in Code | Validation / Startup Guard |
| --- | --- | --- | --- | --- |
| `INHERIT_ENV` | No | **Yes (`staging`)** | `development` | Enables strict staging fail-closed startup guards |
| `INHERIT_SERVICE_NAME` | No | Optional | `inherit-backend` | Identifier string (`inherit-backend` / `inherit-worker`) |
| `INHERIT_LOG_LEVEL` | No | Optional | `INFO` | Standard Python log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `INHERIT_CORS_ORIGINS` | No | **Yes** | `http://localhost:5173` | Comma-separated exact HTTPS staging SPA origins (no `*` wildcard) |
| `DATABASE_URL` | **Yes** | **Yes** | `sqlite:///./inherit_dev.db` | Must be `postgresql+psycopg://...` with `NOSUPERUSER NOBYPASSRLS` role & `?sslmode=require` (`sqlite` rejected in staging) |
| `DB_POOL_SIZE` | No | Optional | `10` | `1 <= value <= 100` (applied cleanly to PostgreSQL engines) |
| `DB_MAX_OVERFLOW` | No | Optional | `10` | `0 <= value <= 100` |
| `DB_POOL_TIMEOUT_SECONDS` | No | Optional | `30` | `1 <= value <= 120` |
| `DB_POOL_RECYCLE_SECONDS` | No | Optional | `1800` | `60 <= value <= 86400` |
| `DB_CONNECT_TIMEOUT_SECONDS` | No | Optional | `10` | `1 <= value <= 60` |
| `DB_STATEMENT_TIMEOUT_MS` | No | Optional | `15000` | `100 <= value <= 300000` (`options=-c statement_timeout=...`) |
| `AUTH_PROVIDER_MODE` | No | **Yes (`oidc_jwks`)** | `dev_jwt` | `dev_jwt` causes fail-closed `RuntimeError` at startup |
| `AUTH_JWKS_URL` | No | **Yes** | `""` | Must be reachable IdP HTTPS JWKS URL |
| `AUTH_ISSUER` | No | **Yes** | `""` | Exact `iss` claim expected in JWTs |
| `AUTH_AUDIENCE` | No | **Yes** | `""` | Exact `aud` claim expected for INHERIT API |
| `STORAGE_BACKEND` | No | **Yes (`s3`)** | `local` | `local` rejected in staging (`s3_bucket` required when `s3`) |
| `S3_BUCKET` | No | **Yes** | `""` | Private S3/R2 bucket name (`RuntimeError` if empty) |
| `S3_REGION` | No | Optional | `us-east-1` | Region name (`auto` supported for R2) |
| `S3_ENDPOINT_URL` | No | For R2 / MinIO | `""` | HTTPS S3-compatible endpoint (leave empty for AWS S3) |
| `S3_KMS_KEY_ID` | No | Recommended | `""` | Enables `aws:kms` encryption when provided; otherwise `AES256` |
| `S3_USE_SSL` | No | Optional | `true` | Must remain `true` in staging/production |
| `S3_SIGNED_URL_EXPIRY_SECONDS` | No | Optional | `120` | Strictly bounded `30 <= value <= 300` |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | **Yes** | Yes if using static S3/R2 keys | *(SDK env)* | Prefer IAM role when on AWS; never pass to frontend |
| `MAX_UPLOAD_BYTES` | No | Optional | `10485760` | Strictly `> 0` bytes (`10 MiB` default) |
| `MALWARE_SCANNER_MODE` | No | **Yes (`clamav`)** | `dev_noop` | `dev_noop` raises `RuntimeError` in staging/production |
| `CLAMAV_HOST` | No | **Yes** | `""` | Internal DNS hostname of private `clamd` container (`RuntimeError` if empty) |
| `CLAMAV_PORT` | No | Optional | `3310` | `1 <= value <= 65535` |
| `CLAMAV_TIMEOUT_SECONDS` | No | Optional | `10.0` | `0 < value <= 60.0` |
| `AI_PROVIDER_MODE` | No | **Yes** | `mock` | `mock` rejected unless `ALLOW_STAGING_MOCK_AI=true` for non-AI infra validation |
| `ALLOW_STAGING_MOCK_AI` | No | Optional | `false` | Explicit staging non-AI verification flag only |
| `ALLOW_DEV_AI_PROVIDER` | No | **Must remain `false`** | `false` | Dev BharatCode adapter remains disabled in staging/production |
| `AI_DAILY_TOKEN_LIMIT_PER_ORG` | No | Optional | `100000` | Per-organization daily token quota default |
| `METRICS_AUTH_TOKEN` | **Yes** | Recommended (`or` operator list) | `""` | Dedicated scraper secret (`X-Metrics-Token` / Bearer) protecting `/api/v1/metrics` |
| `METRICS_OPERATOR_SUBJECTS` | No | Optional (`or` token) | `""` | Comma-separated canonical `external_subject` allowlist permitted to read `/api/v1/metrics` |

---

## 2. Frontend Build-Time Environment Variables (`frontend/.env.example`)

All frontend `VITE_*` values are compiled into static JavaScript assets and are publicly visible in the browser. **Never place secrets here.**

| Variable | Required in Staging? | Purpose |
| --- | --- | --- |
| `VITE_API_BASE_URL` | **Yes** | Staging HTTPS API base URL (e.g. `https://api-staging.inherit.example/api/v1`) |
| `VITE_AUTH_MODE` | **Yes (`oidc_pkce`)** | Switches `LoginPage` exclusively to Organization SSO PKCE flow |
| `VITE_OIDC_AUTHORITY` | **Yes** | OIDC issuer base URL hosting `/.well-known/openid-configuration` |
| `VITE_OIDC_CLIENT_ID` | **Yes** | Public SPA OIDC client ID (PKCE, no client secret) |
| `VITE_OIDC_REDIRECT_URI` | Optional | Defaults to `${window.location.origin}/auth/callback` |
| `VITE_OIDC_SCOPES` | Optional | Defaults to `openid profile email` |
| `VITE_OIDC_AUDIENCE` | Optional | Target API audience parameter for IdPs that require `?audience=` (e.g. Auth0) |
