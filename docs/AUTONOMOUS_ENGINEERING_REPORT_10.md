# INHERIT — Autonomous Engineering Report 10 (Staging & Deployment Readiness)

**Date:** 2026-12-09  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master` (local commits only — nothing pushed)  
**Starting Verified Commit:** `6f2c35073c5d3d99af58df96867318a497fcc4eb` (GitHub Actions Run `#4` — `48321437801`)  
**Overall Staging Status:** **PARTIALLY READY — EXTERNAL DECISIONS & PROVISIONING REQUIRED**

---

## 1. Executive Summary

This phase hardened INHERIT from a local/CI-verified multi-tenant application into an operationally deployable private-staging codebase without provisioning paid cloud resources, weakening PostgreSQL Row-Level Security, or fabricating external integrations.

### Major Implementation Upgrades Completed
1. **Production Containerization & Local Staging Stack:** Added [Dockerfile.backend](file:///D:/Projects/INHERIT/Dockerfile.backend) (multi-stage Python `3.12-slim`, non-root user `inherit`, `[staging]` optional runtime dependencies excluding `pytest`), [frontend/Dockerfile](file:///D:/Projects/INHERIT/frontend/Dockerfile), [frontend/nginx.conf](file:///D:/Projects/INHERIT/frontend/nginx.conf) (non-root Nginx `8080`, security headers, `/auth/callback` SPA fallback), [.dockerignore](file:///D:/Projects/INHERIT/.dockerignore), [docker-compose.yml](file:///D:/Projects/INHERIT/docker-compose.yml) (`postgres:16-alpine`, `migrate`, `backend`, `worker`, `frontend`, plus `storage`/`security` profiles for MinIO and ClamAV), and [01_create_app_role.sql](file:///D:/Projects/INHERIT/infra/postgres-init/01_create_app_role.sql).
2. **Database Pooling & Timeout Hardening:** Extended [config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py) and [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) (`create_db_engine`) with PostgreSQL-only `pool_size`, `max_overflow`, `pool_timeout`, `pool_recycle`, `connect_timeout`, and `statement_timeout` (`-c statement_timeout=...`) while leaving SQLite tests unaffected.
3. **Tenant-Safe Worker Loop:** Added `claim_and_process_next_job`, `run_worker_loop`, and `SIGTERM`/`SIGINT` handling in [runner.py](file:///D:/Projects/INHERIT/worker/runner.py), polling `background_jobs` per organization inside `tenant_transaction` so PostgreSQL `FORCE ROW LEVEL SECURITY` is never bypassed.
4. **Private S3-Compatible Storage (`S3ObjectStorage`):** Implemented [S3ObjectStorage](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py) supporting tenant-prefixed `<organization_id>/<storage_key>` storage, path-traversal validation, default `AES256`/`aws:kms` server-side encryption, zero public ACLs, rollback deletion on DB errors, short-lived presigned download/upload URLs (`<= 300s`), and `GET /api/v1/organizations/{org_id}/projects/{project_id}/documents/{document_id}/download-url`.
5. **Malware Quarantine States & `ClamAVMalwareScanner`:** Added migration [20261209_0005_document_scan_status.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0005_document_scan_status.py) (`scan_status`, `scan_engine`, `scan_signature`, `scan_checked_at` on `documents` & `document_versions` with `server_default='clean'`), implemented TCP `zINSTREAM` `ClamAVMalwareScanner` and startup fail-closed guard (`build_malware_scanner`), enforced `503` fail-closed uploads on scanner outage, `422` rejection + audit/warning log on infected payloads, and `403`/`409` download/presigned-URL/AI-extraction blocks for non-`clean` documents (`pending_scan`, `scanning`, `infected`, `scan_failed`).
6. **OIDC Hardening (`(issuer, subject)` Mapping + Frontend PKCE Scaffold):** Updated [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py) and [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py) to bind users permanently to `f"{issuer}|{sub}"`, reject `email_verified=false`, handle IdP email updates safely without account-takeover collisions, and grant zero automatic organization ownership. Added RFC 7636 PKCE flow ([oidc.ts](file:///D:/Projects/INHERIT/frontend/src/features/auth/oidc.ts), [AuthContext.tsx](file:///D:/Projects/INHERIT/frontend/src/features/auth/AuthContext.tsx), [OidcCallbackPage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/OidcCallbackPage.tsx), [LoginPage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/LoginPage.tsx)) controlled via `VITE_AUTH_MODE=oidc_pkce`.
7. **Observability & Recursive Secret Redaction:** Added aggregate [metrics.py](file:///D:/Projects/INHERIT/backend/app/core/metrics.py) + `GET /api/v1/metrics` without tenant IDs/PII/secrets and fixed nested dict/list secret, signature, and signed-URL redaction plus `INHERIT_SERVICE_NAME` in [logging.py](file:///D:/Projects/INHERIT/backend/app/core/logging.py).
8. **Manual-Gated Staging CD Workflow:** Created [.github/workflows/staging-deploy.yml](file:///D:/Projects/INHERIT/.github/workflows/staging-deploy.yml) (`workflow_dispatch`, protected `staging` GitHub Environment gate, image builds, Alembic migration gate, `/api/v1/ready` smoke check).

---

## 2. Verification Results Observed Locally

| Verification Check | Command & Scope | Exact Observed Result | External / Remaining Condition |
| --- | --- | --- | --- |
| **Backend Pytest Suite** | `D:\Projects\INHERIT\.venv\Scripts\python.exe -m pytest -v -rs` (in `D:\Projects\INHERIT`) | **44 passed, 1 skipped** (`test_live_postgresql_rls_non_superuser_isolation` skipped because local `TEST_DATABASE_URL` is unset; executed live in CI Run `#4` and kept mandatory in `ci.yml` with `INHERIT_REQUIRE_PG_RLS=1`) | Re-run automatically in CI once user approves push |
| **Phase 0 Deterministic Spike** | `scripts/phase0_spike.py` | **PASSED** (`exit code 0`) | None |
| **Local Backup/Restore Simulation** | `scripts/verify_local_backup_restore.py` | **PASSED** (`exit code 0`, `sha256` verified) | Live PG 16 + S3 restore drill pending (Gate G3) |
| **Alembic Migration Round-Trip (SQLite)** | `alembic -c alembic.ini upgrade head -> current -> downgrade base -> upgrade head` on disposable temp DB | **PASSED** (`20261209_0001` through `20261209_0005` clean round-trip) | PG 16 execution occurs in CI / staging deploy |
| **Frontend Unit Tests & Build** | `npm test` (Vitest) & `npm run build` (`tsc -b && vite build`) | **7 passed** across 2 files (`App.test.tsx` 5, `oidc.test.ts` 2); Vite build succeeded (`4.27s`) | None |
| **Playwright Browser E2E** | `npx playwright test --reporter=list` | **11 passed** (`47.4s`) | None |
| **YAML & Secret Hygiene Checks** | Python `yaml.safe_load` on `ci.yml`, `staging-deploy.yml`, `docker-compose.yml`; secret scan across `47` changed/untracked files | **PASSED** (`YAML_AND_ALEMBIC_ROUNDTRIP_OK`, zero secrets found) | None |
| **Docker Image / Compose Execution** | Static file review only | **NOT RUN LOCALLY** (`DOCKER=False` on host) | User must validate `docker compose build` / `up` on Docker host or CI |

---

## 3. Updated Release Gate Matrix (G1–G5)

| Gate | Status | Notes |
| --- | --- | --- |
| **G1 — PostgreSQL 16 Live RLS (`NOSUPERUSER NOBYPASSRLS`)** | **Verified on CI Run `#4`** (`48321437801`); `0005` ready for CI verification | Re-verify in CI after approved push; provision `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) on managed PG 16 |
| **G2 — Green GitHub Actions CI (`ci.yml`)** | **Verified on `6f2c350`**; `staging-deploy.yml` added as manual gate | Push remaining local commit only upon user approval |
| **G3 — Staging PostgreSQL PITR & S3 Restore Drill** | **Code & Runbook Ready (Blocked on Infra)** | Requires managed PG 16 + S3/R2 bucket provisioning |
| **G4 — Live Managed OIDC Authentication** | **Backend & SPA PKCE Ready (Blocked on IdP)** | Requires creating Auth0 / Clerk / OIDC tenant and setting env vars |
| **G5 — Live Malware Scan & Approved Commercial AI Terms** | **ClamAV Adapter & Quarantine Complete (Blocked on Sidecar/Vendor)** | Requires private `clamav` container & written AI ZDR/DPA contract (`BharatCodeDevProvider` remains disabled) |

---

## 4. Exact Documentation Added / Updated

- [HOSTING_PROVIDER_COMPARISON.md](file:///D:/Projects/INHERIT/docs/deployment/HOSTING_PROVIDER_COMPARISON.md)
- [STAGING_ARCHITECTURE.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_ARCHITECTURE.md)
- [STAGING_ENVIRONMENT_VARIABLES.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_ENVIRONMENT_VARIABLES.md)
- [CONTAINER_DEPLOYMENT.md](file:///D:/Projects/INHERIT/docs/deployment/CONTAINER_DEPLOYMENT.md)
- [MANAGED_POSTGRESQL_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/MANAGED_POSTGRESQL_SETUP.md)
- [S3_OBJECT_STORAGE_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/S3_OBJECT_STORAGE_SETUP.md)
- [MALWARE_SCANNING_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/MALWARE_SCANNING_SETUP.md)
- [OIDC_STAGING_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/OIDC_STAGING_SETUP.md)
- [STAGING_CICD.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_CICD.md)
- [STAGING_BACKUP_AND_RESTORE.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_BACKUP_AND_RESTORE.md)
- [OBSERVABILITY.md](file:///D:/Projects/INHERIT/docs/deployment/OBSERVABILITY.md)
- [STAGING_THREAT_MODEL.md](file:///D:/Projects/INHERIT/docs/security/STAGING_THREAT_MODEL.md)
- [AUTONOMOUS_ENGINEERING_REPORT_10.md](file:///D:/Projects/INHERIT/docs/AUTONOMOUS_ENGINEERING_REPORT_10.md)
