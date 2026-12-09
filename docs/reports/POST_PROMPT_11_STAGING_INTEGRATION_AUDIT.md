# INHERIT — Post-Prompt 11 Staging Integration Audit & Hardening Report

**Date:** 2026-12-09  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master`  
**Baseline Prior to Audit:** `853ec3fe96d333a67f0ade6f21813a31791a8b35` (`853ec3f`)  
**Remote (`origin/master`):** `6f2c35073c5d3d99af58df96867318a497fcc4eb` (unpushed)  
**Final Release Decision:** **CONDITIONALLY READY — EXTERNAL GATES REMAIN**

---

## 1. Executive Summary

This security and staging-integration audit verified Prompt 10's infrastructure readiness work (`0005` migration, `S3ObjectStorage`, `ClamAVMalwareScanner`, OIDC PKCE scaffold, `/api/v1/metrics`, worker loop, Docker/Compose, and manual staging CD) and resolved **eight concrete security, integrity, and verification defects** before any staging push or cloud provisioning occurs.

Most notably, the audit identified and fixed:
1. Unauthenticated exposure of `GET /api/v1/metrics` (**Critical**),
2. Incomplete malware scan state-machine rules allowing terminal `infected` records to be re-scanned to `clean` and lacking `scan_checksum` content-digest binding (**Critical**),
3. Missing PostgreSQL 16 live verification assertions specifically for migration `0005` pre-existing row backfill and downgrade/re-upgrade (**High**),
4. Missing OIDC PKCE `nonce` generation/ID-token verification, callback authorization lifetime (`10 min`), one-time replay consumption, and open-redirect URL validation (**High**), plus
5. Defense-in-depth hardening for S3 encoded path traversal, ClamAV empty/oversized payload and bounded socket reply handling, worker archived/deleted project guards + exponential retry backoff, Compose loopback port bindings, Nginx `Content-Security-Policy` + `server_tokens off`, and least-privilege staging workflow permissions.

---

## 2. Exact Git State Before & During Audit

- **Branch:** `master`
- **Baseline Local HEAD:** `853ec3fe96d333a67f0ade6f21813a31791a8b35`
- **Remote `origin/master`:** `6f2c35073c5d3d99af58df96867318a497fcc4eb` (confirmed untouched via local ref; offline `git ls-remote` failed due to local Schannel root certificate trust; nothing pushed).
- **Working Tree Before Fixes:** Clean (`nothing to commit, working tree clean`).

---

## 3. Baseline Verification Before Audit Changes

- **Backend pytest (`pytest -v -rs`):** `44 passed, 1 skipped` (`exit code 0`; live PG test skipped due to unset `TEST_DATABASE_URL`).
- **Phase 0 Spike (`scripts/phase0_spike.py`):** `PASSED` (`exit code 0`).
- **Frontend Vitest & Vite Build (`npm test && npm run build`):** `7 passed`, production build succeeded (`exit code 0`).

---

## 4. Migration 0005 & PostgreSQL 16 RLS Audit

- **Files Inspected:** [20261209_0005_document_scan_status.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0005_document_scan_status.py), migrations `0001`–`0004`, [knowledge.py](file:///D:/Projects/INHERIT/backend/app/models/knowledge.py), [env.py](file:///D:/Projects/INHERIT/backend/migrations/env.py), [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml), and [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py).
- **Findings:**
  - Migration `0005` (`down_revision = "20261209_0004"`) cleanly uses `batch_alter_table`, non-null `scan_status` (`server_default="clean"`), and nullable metadata columns, keeping raw pre-0005 SQL inserts working.
  - Added `scan_checksum` (`String(128)`, nullable) to both `documents` and `document_versions` inside unpushed migration `0005`, plus SQL backfill `UPDATE documents SET scan_checksum = checksum WHERE scan_status = 'clean' AND scan_checksum IS NULL` so pre-existing clean rows carry valid digest bindings after upgrade.
  - Expanded [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) (`test_offline_postgresql_migration_sql_contains_rls_and_fks` + `test_live_postgresql_rls_non_superuser_isolation`) to explicitly test: `head` `20261209_0005`, `information_schema.columns` types/defaults, downgrade `0005 -> 20261209_0004`, inserting pre-0005 document rows, upgrading `20261209_0004 -> 0005` and verifying automatic `'clean'` + `scan_checksum` backfill, downgrade `0005 -> 0003 -> head`, and verifying `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` across all 30 tenant tables under `inherit_app_rls_test` (`rolsuper=false`, `rolbypassrls=false`).
- **Verification Label:**
  - Offline SQLite migration round-trip (`0001 -> 0005 -> base -> 0005`) and `--sql` PostgreSQL DDL generation: **Verified locally**
  - Live PostgreSQL 16 execution of Migration `0005` & RLS: **Not verified — external provisioning required** (awaiting user-approved push to trigger GitHub Actions PostgreSQL 16 CI; `0001`–`0004` were **Verified in PostgreSQL 16 CI** in Run `#4` `48321437801`).

---

## 5. Malware Scanning, Scan State Machine & S3 Security Audit

### 5.1 Scan State Machine & Digest Binding ([document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py))
- **Defect Found (Critical):** Prior `run_document_version_scan` did not enforce allowed state transitions, permitting an `infected` version to be re-scanned to `clean`, and did not bind `scan_status="clean"` to a stored `scan_checksum` digest matching the active file bytes.
- **Fix Implemented:**
  - Enforced `ALLOWED_SCAN_TRANSITIONS`: `pending_scan -> {scanning}`, `scanning -> {clean, infected, scan_failed}`, `scan_failed -> {scanning}` (ONLY via `is_retry=True`), and terminal `infected -> {}` / `clean -> {}`.
  - Added SHA-256 verification before scan (`actual_checksum != version.checksum` fails closed) and stored `scan_checksum` strictly on `clean` outcomes; resetting `scan_checksum = None` on deferred `upload_project_document(..., existing_document_id=...)`.
  - Updated `_assert_document_clean` and `knowledge_service.extract_claims_from_source` to reject downloads, presigned URLs (`403`), and AI extraction (`409`) whenever `scan_status != "clean"` or `scan_checksum != checksum`.
- **Verification Label:** **Verified locally** with deterministic stub scanners (`StubScanner`) and local SQLite persistence in [test_staging_readiness.py](file:///D:/Projects/INHERIT/backend/tests/test_staging_readiness.py).

### 5.2 `ClamAVMalwareScanner` ([uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py))
- **Defect Found (High):** `ClamAVMalwareScanner` lacked direct empty-payload / max-buffer size enforcement (`max_scan_bytes`) and unbounded socket reply truncation checks.
- **Fix Implemented:** Added explicit `len(content) == 0` / `len(content) > max_scan_bytes` fail-closed returns and `4096`-byte reply read cap alongside `zINSTREAM\0` `!I` length framing and `\x00\x00\x00\x00` termination.
- **Verification Label:** Mocked `_communicate_instream` replies & timeout checks are **Verified with a mock**; live TCP daemon integration against `clamav/clamav:1.4` is **Not verified — external provisioning required**.

### 5.3 `S3ObjectStorage` ([storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py))
- **Audit Results & Hardening:** Confirmed `<organization_id>/<storage_key>` isolation, zero public ACLs, `AES256`/`aws:kms` server-side encryption, DB-failure object rollback cleanup, `<= 300s` presigned TTL bounds, sanitized `ResponseContentDisposition`, and server-controlled expiry (query overrides ignored). Added explicit `urllib.parse.unquote` check rejecting URL-encoded traversal (`%2e%2e`, `%2f`).
- **Verification Label:** **Verified with a mock** (`FakeS3Client`); live S3/R2 & KMS bucket testing is **Not verified — external provisioning required**.

---

## 6. OIDC PKCE & Identity Security Audit

- **Files Inspected:** [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py), [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py), [oidc.ts](file:///D:/Projects/INHERIT/frontend/src/features/auth/oidc.ts), [AuthContext.tsx](file:///D:/Projects/INHERIT/frontend/src/features/auth/AuthContext.tsx), [OidcCallbackPage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/OidcCallbackPage.tsx).
- **Defects Found (High):**
  - SPA PKCE generated `state` and `S256` verifier but did NOT generate or verify `nonce` in the returned `id_token`.
  - No authorization age limit (`10` minutes) or single-use state invalidation on failed error callbacks.
  - No scheme/credential validation on OIDC endpoints/redirect URIs or same-origin verification helper for post-logout redirects.
  - Backend `OIDCJwksAuthProvider.verify_token` did not expose optional `expected_nonce` validation.
- **Fixes Implemented:** Added `nonce` generation + ID-token `nonce` verification, 10-minute authorization TTL, upfront `clearPendingOidcTransaction()` replay prevention, `assertSafeOidcUrl` HTTPS enforcement (`http://localhost`/`127.0.0.1` allowed locally only), `buildSafeOidcLogoutUrl`, and `expected_nonce` checking in `OIDCJwksAuthProvider`. Verified `(issuer, subject)` mapping, email update collision defense (`401`), `email_verified=false` rejection, inactive-user blocking, and zero auto-org grants. Tokens remain scoped to `sessionStorage` rather than `localStorage` (documenting future BFF `HttpOnly` cookie path in [OIDC_STAGING_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/OIDC_STAGING_SETUP.md)).
- **Verification Label:** **Verified with a mock** (`jwt.decode` mock + Vitest PKCE mock fetch); live IdP browser SSO is **Not verified — external provisioning required**.

---

## 7. Protected Metrics Endpoint Audit

- **Defect Found (Critical):** `GET /api/v1/metrics` in [core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py) was publicly accessible without authentication or authorization.
- **Fix Implemented:** Protected `GET /api/v1/metrics` to fail closed: requires either constant-time `METRICS_AUTH_TOKEN` (`X-Metrics-Token` or Bearer) or an authenticated `User` allowlisted in `METRICS_OPERATOR_SUBJECTS`. Returns `401` to anonymous callers, `403` to ordinary project/org members, and `200` to authorized operators/monitoring scrapers with zero tenant IDs, emails, or tokens in payload or logs.
- **Verification Label:** **Verified locally**.

---

## 8. Worker Lifecycle & Static Container/Workflow Audit

- **Worker Hardening ([runner.py](file:///D:/Projects/INHERIT/worker/runner.py)):** Added `Project.status == "active"` check before execution (archived/deleted project jobs fail cleanly rather than running), bounded exponential backoff (`compute_retry_backoff_seconds`, max `300s`) for `retry_scheduled` jobs, and verified per-tenant `tenant_transaction` polling without bypassing RLS plus `SIGTERM`/`SIGINT` loop exit. **Verified locally**.
- **Container & Nginx Static Audit:** Verified non-root `USER inherit` / `USER nginx`, `.dockerignore` exclusions, `.[staging]` dependency isolation, loopback-only host port bindings (`127.0.0.1:...`) on Postgres/MinIO/ClamAV in [docker-compose.yml](file:///D:/Projects/INHERIT/docker-compose.yml), added `server_tokens off;` + `Content-Security-Policy` in [nginx.conf](file:///D:/Projects/INHERIT/frontend/nginx.conf), and trimmed [staging-deploy.yml](file:///D:/Projects/INHERIT/.github/workflows/staging-deploy.yml) `permissions` strictly to `contents: read`.
- **Verification Label:** **Statically reviewed** (via unit test `test_docker_compose_nginx_and_staging_workflow_static_security` and `yaml.safe_load`; live `docker build`/`docker compose` runtime is **Not verified — external provisioning required**, `DOCKER=False` locally).

---

## 9. Final Regression Test Results (Observed After Final Code Edits)

| Suite / Command | Exact Result | Exit Code | Verification Mode |
| --- | --- | --- | --- |
| `D:\Projects\INHERIT\.venv\Scripts\python.exe -m pytest -v -rs` | **45 passed, 1 skipped** (`test_live_postgresql_rls_non_superuser_isolation` skipped: local `TEST_DATABASE_URL` unset) | `0` | Verified locally (mix of real FastAPI/SQLite + mocked S3/ClamAV/OIDC) |
| `D:\Projects\INHERIT\.venv\Scripts\python.exe scripts/phase0_spike.py` | **PASSED** (`All Phase 0 checks passed`) | `0` | Verified locally |
| `D:\Projects\INHERIT\.venv\Scripts\python.exe scripts/verify_local_backup_restore.py` | **PASSED** (`sha256` match verified) | `0` | Verified locally |
| Alembic round-trip (`upgrade head -> downgrade base -> upgrade head`, `-c alembic.ini`) | **PASSED** (`20261209_0001`..`20261209_0005`) | `0` | Verified locally (SQLite) |
| Frontend `npm test` (Vitest) & `npm run build` | **7 passed** (`App.test.tsx` 5, `oidc.test.ts` 2); Vite build **`4.78s`** | `0` | Verified locally |
| Browser E2E (`npx playwright test --reporter=list`) | **11 passed** (`47.5s`) | `0` | Verified locally |
| YAML syntax + secret scan (`24` changed files) + `git diff --check` | **PASSED** (`BACKEND_ALL_OK`, `SCANNED_FILES=24`, zero secret matches) | `0` | Verified locally |

---

## 10. Release Gate Assessment (G1–G8)

| Gate | Requirement | Current Status | Blocking Evidence / Next Step |
| --- | --- | --- | --- |
| **G1** | PostgreSQL 16 migrations (`0005`) & live `NOBYPASSRLS` RLS | **0001–0004 Verified in PG 16 CI; 0005 Ready for CI** | Approve push so CI executes updated `test_postgresql_rls.py` against PG 16 |
| **G2** | GitHub CI reliability (`ci.yml`) | **Run #4 Green on `6f2c350`; local hardening awaiting push** | Push remaining local commits upon user approval |
| **G3** | Staging PostgreSQL + S3 backup and restore drill | **Not verified — external provisioning required** | Provision managed PG 16 + S3/R2 bucket and run PITR + version restore drill |
| **G4** | Live managed OIDC provider verification | **Not verified — external provisioning required** | Configure Auth0/Clerk/OIDC staging tenant & verify real PKCE login |
| **G5** | Live malware scanning integration (`clamd`) | **Not verified — external provisioning required** | Deploy private `clamav` container & verify real EICAR test rejection end-to-end |
| **G6** | Commercial AI provider legal / ZDR / DPA terms | **Not verified — external approval required** | Obtain contractual ZDR & data-processing terms (`BharatCodeDevProvider` blocked in staging) |
| **G7** | Metrics & operational monitoring access control | **Verified locally** | Provision `METRICS_AUTH_TOKEN` / `METRICS_OPERATOR_SUBJECTS` in staging secret manager |
| **G8** | Docker / container runtime & Compose networking | **Statically reviewed — Docker runtime not tested** | Validate `docker compose build` / `up` on Docker-enabled host |

**Final Release Decision:** **CONDITIONALLY READY — EXTERNAL GATES REMAIN** (engineering & security hardening verified locally; live PG 16 `0005` CI run plus Gates G3, G4, G5, G6, and Docker build remain pending user approval/provisioning).
