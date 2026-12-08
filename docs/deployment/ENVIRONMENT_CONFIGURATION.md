# INHERIT — Environment Configuration Audit & Staging Inventory

**Source Settings Class:** [Settings](file:///D:/Projects/INHERIT/backend/app/core/config.py)  
**Template File:** [.env.example](file:///D:/Projects/INHERIT/.env.example)

---

## 1. Fail-Closed Startup Enforcement (`staging` & `production`)

Verified in [main.py](file:///D:/Projects/INHERIT/backend/app/main.py), [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py), [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), and [factory.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/factory.py) (backed by `test_security_hardening.py`):

| Unsafe Fallback | Development / Test | Staging Requirement | Production Requirement | Enforcement |
| --- | --- | --- | --- | --- |
| `AUTH_PROVIDER_MODE=dev_jwt` | Allowed (explicit secret >= 32 chars) | **Forbidden** (startup raises `RuntimeError`; `/auth/dev-login` returns `403`) | **Forbidden** | `DevJwtAuthProvider.__init__` |
| Incomplete `oidc_jwks` (`AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`) | N/A unless enabled | **Forbidden** (startup raises `RuntimeError`) | **Forbidden** | `OIDCJwksAuthProvider.__init__` |
| `STORAGE_BACKEND=local` | Allowed (`./local_storage`) | **Forbidden** (startup raises `RuntimeError`) | **Forbidden** | `build_object_storage` |
| `DATABASE_URL` starting with `sqlite` | Allowed | **Forbidden** (startup raises `RuntimeError`) | **Forbidden** | `create_app` |
| `AI_PROVIDER_MODE=mock` | Allowed | **Forbidden silently** (requires explicit `ALLOW_STAGING_MOCK_AI=true` only for non-AI infra tests) | **Forbidden** | `build_ai_provider` |
| `AI_PROVIDER_MODE=dev_bharatcode` | Opt-in (`ALLOW_DEV_AI_PROVIDER=true`) | **Forbidden** (`RuntimeError`) | **Forbidden** (`RuntimeError`) | `BharatCodeDevProvider.__init__` |

---

## 2. Complete Configuration Variable Inventory

### 2.1 Core Runtime, CORS, Logging & Rate Limits

| Variable | Purpose | Req/Opt | Dev Default | Staging Requirement | Secret? |
| --- | --- | --- | --- | --- | --- |
| `INHERIT_ENV` | Selects runtime environment guardrails & rate limit (`test=2000`, `development=300`, `staging/production=120` req/min/IP) | Required | `development` | `staging` | No |
| `INHERIT_LOG_LEVEL` | Python structured JSON logger verbosity | Optional | `INFO` | `INFO` or `WARNING` | No |
| `INHERIT_CORS_ORIGINS` | Comma-separated allowed frontend origins | Required | `http://localhost:5173` | Exact staging SPA HTTPS origin (no `*`) | No |

### 2.2 Database & PostgreSQL RLS Variables

| Variable | Purpose | Req/Opt | Dev Default | Staging Requirement | Secret? |
| --- | --- | --- | --- | --- | --- |
| `DATABASE_URL` | Primary SQLAlchemy connection string | Required | `sqlite:///./inherit_dev.db` | PostgreSQL 16 DSN with `sslmode=require` using a **`NOSUPERUSER NOBYPASSRLS`** runtime role | **Yes** (contains DB credentials) |
| `MIGRATION_DATABASE_URL` / `ALEMBIC_DB_URL` *(deploy only)* | Separate owner/migration DSN for `alembic upgrade head` | Deploy-only | Same as `DATABASE_URL` | Privileged schema-owner DSN used solely during CI/CD migration step | **Yes** |
| `TEST_DATABASE_URL` / `TEST_POSTGRES_URL` | Disposable PostgreSQL 15+/16 test DSN for RLS tests | Test-only | Empty `""` | Set in CI `backend-and-rls` / disposable local PG tests; **never** point at production | **Yes** |
| `INHERIT_REQUIRE_PG_RLS` | Fails pytest if `test_live_postgresql_rls_non_superuser_isolation` would skip | CI-only | Unset | Set `"1"` in CI / RLS verification runs | No |

*(Note: PostgreSQL RLS context variables `app.current_organization_id` and `app.current_user_id` are transaction-local DB GUCs managed automatically via `set_config(..., true)` in `session.py`, not OS environment variables.)*

### 2.3 Authentication & OIDC Variables

| Variable | Purpose | Req/Opt | Dev Default | Staging Requirement | Secret? |
| --- | --- | --- | --- | --- | --- |
| `AUTH_PROVIDER_MODE` | Selects auth verifier (`dev_jwt` or `oidc_jwks`) | Required | `dev_jwt` | `oidc_jwks` | No |
| `AUTH_JWT_SECRET` | HS256 secret for `dev_jwt` mode (>= 32 bytes recommended) | Dev-only | Empty `""` | Leave unset in staging/production | **Yes** (dev secret) |
| `AUTH_JWKS_URL` | Managed OIDC JWKS endpoint URL | Staging Req | Empty `""` | Exact HTTPS IdP `/.well-known/jwks.json` | No |
| `AUTH_ISSUER` | Expected JWT `iss` claim | Staging Req | Empty `""` | Exact IdP issuer URL | No |
| `AUTH_AUDIENCE` | Expected JWT `aud` claim | Staging Req | Empty `""` | Exact registered API audience identifier | No |

### 2.4 Object Storage, Upload Limits & Malware Scanning

| Variable | Purpose | Req/Opt | Dev Default | Staging Requirement | Secret? |
| --- | --- | --- | --- | --- | --- |
| `STORAGE_BACKEND` | Object storage adapter (`local` or `s3_stub` -> S3/R2 adapter needed before beta uploads) | Required | `local` | Real S3/R2 adapter (never `local`; replace `s3_stub` before live upload beta) | No |
| `LOCAL_STORAGE_ROOT` | Local filesystem upload directory | Dev-only | `./local_storage` | Unused in staging/prod (`local` forbidden) | No |
| `MAX_UPLOAD_BYTES` | Max document payload size (`gt=0`) enforced on `upload_document` | Optional | `10485760` (10 MiB) | Explicit cap (e.g. `10485760`–`26214400`) | No |
| `MALWARE_SCANNER_MODE` *(target integration)* | Planned ClamAV / scan hook toggle (`STORAGE_AND_MALWARE_SCANNING.md`) | Planned | `DevNoOpMalwareScanner` | Real network-isolated scanner before Gate G5 signoff | No (if endpoint only; Yes if API key) |
| `S3_BUCKET` / `S3_REGION` / `S3_ENDPOINT` / IAM keys *(target integration)* | Planned private bucket configuration | Planned | Not present in `config.py` yet | KMS-encrypted private bucket + least-privilege credentials | **Yes** (credentials) |

### 2.5 AI Provider, Quotas, Worker & Backup

| Variable | Purpose | Req/Opt | Dev Default | Staging Requirement | Secret? |
| --- | --- | --- | --- | --- | --- |
| `AI_PROVIDER_MODE` | Active AI backend selector (`mock` or `dev_bharatcode`; commercial provider TBD) | Required | `mock` | Approved commercial AI provider (or `ALLOW_STAGING_MOCK_AI=true` solely for non-AI infra tests) | No |
| `ALLOW_DEV_AI_PROVIDER` | Guard flag for `BharatCodeDevProvider` | Dev-only | `false` | `false` | No |
| `ALLOW_STAGING_MOCK_AI` | Explicit non-AI staging verification flag | Optional | `false` | `false` by default; temporary `true` only until Gate G5 AI provider clears | No |
| `BHARATCODE_API_KEY` | Bearer key for dev-only BharatCode spike | Dev-only | Empty `""` | Unset in staging until commercial provider adapter replaces dev stub | **Yes** |
| `BHARATCODE_BASE_URL` | Base URL for OpenAI-compatible dev endpoint | Dev-only | Empty `""` | Unset | No |
| `BHARATCODE_MODEL` | Default model ID for dev spike | Dev-only | Empty `""` | Unset | No |
| `AI_DAILY_TOKEN_LIMIT_PER_ORG` | Default daily AI token ceiling (`gt=0`) | Optional | `100000` | Enforced quota matched to budget | No |
| Worker Process *(execution flag)* | Tenant-scoped job runner (`worker/runner.py`) | Runtime | In-repo callable | Dedicated worker process using same `DATABASE_URL` (`NOSUPERUSER NOBYPASSRLS`) | Shares `DATABASE_URL` |
| Backup Variables *(ops only)* | `RESTORE_DATABASE_URL`, bucket snapshot prefix (`BACKUP_AND_RECOVERY.md`) | Ops-only | Unset | Isolated restore target + dedicated backup IAM role | **Yes** |
| `VITE_API_BASE_URL` *(frontend)* | Build-time SPA API base URL | Optional | Relative `/api/v1` (Vite proxy) | Public HTTPS staging API base URL (never put secrets in `VITE_*`) | No |
