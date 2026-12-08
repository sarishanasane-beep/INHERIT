# INHERIT — Autonomous Engineering Report 04
## PostgreSQL RLS Verification, CI Validation, E2E Quality & Release Confidence

---

## 1. Executive Summary

Prompt 04 audited INHERIT at commit `ff305d2` (`D:\Projects\INHERIT`) to evaluate PostgreSQL Row-Level Security readiness, CI determinism, Playwright E2E independence, application security boundaries, and recovery preparedness before controlled private beta.

**Summary Outcome:** Application code, database migrations (`0001`–`0004`), security invariants (`32 passed, 1 skipped` backend tests), deterministic AI grounding (`phase0_spike.py`), local SQLite backup/restore parity (`exit 0`), frontend unit tests (`5 passed`), production Vite build (`exit 0`), and all `11` refactored Playwright specs (`journeys.spec.ts` Journeys A–F + `authorization.spec.ts`) pass cleanly. However, because `psql`, `docker`, and remote cloud/OIDC infrastructure are absent on this Windows workstation, **live PostgreSQL 16 RLS runtime execution**, **remote GitHub Actions dispatch**, **live OIDC IdP integration**, and **PostgreSQL `pg_dump`/`pg_restore` drills** remain **BLOCKED** / **NOT VERIFIED** locally. Private beta is therefore **NOT APPROVED** until external Gates G1–G5 clear.

---

## 2. Repository Baseline Reviewed

- **Repository Root:** `D:\Projects\INHERIT` (branch `master`, starting clean at `ff305d2` — `feat: complete INHERIT workflows, Playwright E2E suite, demo seed, and CI hardening`).
- **OneDrive Boundary Rule Preserved:** Original archived folder (`C:\Users\Priya\OneDrive\Documents\HACKATHON\INHERIT--\INHERIT`) was left untouched.
- **Host Capability Baseline:** Python `3.12.10` (`.venv`), Node/npm/Playwright Chromium available; `psql`, `pg_ctl`, `initdb`, `docker`, and `gh` absent on `PATH`; `TEST_DATABASE_URL` unset.

---

## 3. PostgreSQL Migration and RLS Verification Results

Status: **PARTIALLY VERIFIED** — Detailed in [POSTGRESQL_RLS_VERIFICATION.md](file:///D:/Projects/INHERIT/docs/testing/POSTGRESQL_RLS_VERIFICATION.md).

- **ORM & Migration Coverage:** Verified all `32` ORM tables (`2` global tables: `organizations`, `users`; `30` tenant-owned tables in `TENANT_TABLES` under `ENABLE` + `FORCE ROW LEVEL SECURITY`). Verified `24` non-nullable project-scoped tables carry composite FKs referencing `["projects.organization_id", "projects.id"]`.
- **Two Real PG 16 `NOBYPASSRLS` Blockers Found & Fixed:**
  1. [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py): Moved `set_tenant_context(db, organization_id)` before `OrganizationMember` / `Project` queries inside `require_org_member` and `require_project_in_org` so queries never execute under empty RLS context.
  2. [20261209_0004_rls_self_discovery_policies.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0004_rls_self_discovery_policies.py) + [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) + [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py): Added transaction-local `set_user_context(db, user_id)` inside `get_current_user` (cleared by `clear_tenant_context`) and user self-discovery `SELECT`/`UPDATE` policies on `organization_members` and `notifications` **strictly gated** to unset `app.current_organization_id`, keeping all `INSERT`/`DELETE` and org-scoped reads isolated.
- **Migration Round-Trip & Offline DDL:** Alembic SQLite round-trip (`0001 -> 0004 -> 0001 -> 0004`) passed (`ALEMBIC_ROUNDTRIP=OK`), and `test_offline_postgresql_migration_sql_contains_rls_and_fks` passed locally asserting all `30` `TENANT_TABLES`, composite FKs, and `0004` policies in `--sql` output.
- **Expanded Live Isolation Test (`test_live_postgresql_rls_non_superuser_isolation`):** Added `INHERIT_REQUIRE_PG_RLS == "1"` fail-on-skip guard plus live `NOBYPASSRLS` checks across missing context (`0` rows), pooled `pool_size=1` context reuse, cross-tenant `WITH CHECK` rejection, composite FK `IntegrityError`, `app.current_user_id` self-discovery, and end-to-end FastAPI + `worker.runner.process_single_job` isolation. Skipped cleanly locally due to missing `TEST_DATABASE_URL` (**BLOCKED** on host).

---

## 4. CI Workflow Validation Results

Status: **PARTIALLY VERIFIED** — Detailed in [CI_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/CI_VERIFICATION_REPORT.md).

- Hardened [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml): updated Postgres health-check command to `pg_isready -U postgres -d inherit_test`, set `INHERIT_REQUIRE_PG_RLS: "1"`, and invoked `python -m pytest -v -rs backend/tests` so CI fails if PostgreSQL RLS skips.
- Verified YAML syntax (`CI_YAML_JOBS= ['backend-and-rls', 'frontend', 'playwright-e2e']`). Local command equivalents passed; remote GitHub-hosted runner execution remains **NOT VERIFIED** because changes stay uncommitted/unpushed per policy.

---

## 5. Playwright E2E Refactoring & Quality Results

Status: **VERIFIED** (`11 passed in 46.0s`) — Detailed in [E2E_QUALITY_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/E2E_QUALITY_REPORT.md).

- Replaced monolithic `frontend/e2e/inherit.spec.ts` with [helpers.ts](file:///D:/Projects/INHERIT/frontend/e2e/helpers.ts), [journeys.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/journeys.spec.ts) (`6` independent workflows: Journeys A–F with backend reload persistence and negative checks), and [authorization.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/authorization.spec.ts) (`5` fail-closed AuthZ, cross-tenant, private chat, and revoked grant tests). Zero `waitForTimeout` calls used.
- **Root-Cause Application Fixes Triggered by Refactoring:**
  1. [main.py](file:///D:/Projects/INHERIT/backend/app/main.py): Raised `test`-mode per-IP rate limit to `2000 req/min` (keeping `development=300`, `staging/production=120`) and added `http_rate_limited` warning logs + `request_id_ctx.set(None)` cleanup on `429`.
  2. [WorkspacePage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/WorkspacePage.tsx): Rendered `orgsQuery.error ?? projectsQuery.error` in an explicit alert banner instead of falling back to `"Create a Project Workspace"` during failed API calls.

---

## 6. Security, Authorization & Tenant Isolation Findings and Fixes

Status: **PARTIALLY VERIFIED** — Detailed in [SECURITY_RELEASE_REVIEW.md](file:///D:/Projects/INHERIT/docs/testing/SECURITY_RELEASE_REVIEW.md).

- [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py): Added `"verify_nbf": True` on `DevJwtAuthProvider` and enforced non-empty `AUTH_ISSUER` and `AUTH_AUDIENCE` inside `OIDCJwksAuthProvider.__init__` when `inherit_env` is `staging` or `production`.
- [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py) & [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py): Wired `max_bytes=settings.max_upload_bytes` through `upload_document` -> `upload_project_document` (`413` / `file_too_large`).
- [knowledge_handover_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/knowledge_handover_routes.py): Passed `settings: Settings = Depends(get_app_settings)` into `build_ai_provider(settings)` on `/knowledge/extract` and `/assistant/ask`.
- Verified SSRF protection (`url_safety.py`, `github_public.py`), DOMPurify XSS sanitization (`sanitize.ts`), and negative upload/privilege checks (`test_security_hardening.py`: `7 passed`).

---

## 7. Backup, Recovery & Reliability Findings

Status: **PARTIALLY VERIFIED** — Detailed in [RECOVERY_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/RECOVERY_VERIFICATION_REPORT.md) and [BACKUP_AND_RECOVERY.md](file:///D:/Projects/INHERIT/docs/BACKUP_AND_RECOVERY.md).

- **Verified:** `scripts/verify_local_backup_restore.py` (`BACKUP_EXIT=0`, `663,552`-byte SQLite backup + storage snapshot restored to fresh paths with matching download SHA-256 `5ca640fcbb8a8447af08e6a3b36f58148980519dd1b2c86f13332186e28eeab3`), blob rollback on DB failure, readiness probe, and worker retry/tenant isolation.
- **Enhanced Runbook:** Added explicit RPO (≤ 15 min staging / ≤ 5 min production WAL PITR), RTO (≤ 60 min), KMS encryption, backup IAM separation, DB/object snapshot ordering, post-restore Alembic/RLS parity gates, and monthly drill cadence. PostgreSQL `pg_dump`/`pg_restore` execution remains **BLOCKED** locally.

---

## 8. AI Safety, Cost & Licensing Verification Status

Status: **PARTIALLY VERIFIED** (Local deterministic grounding & route wiring **VERIFIED**; Commercial provider terms & live API usage **NOT VERIFIED**)

- `scripts/phase0_spike.py` (`SPIKE_EXIT=0`) and `test_handover_and_knowledge_eval.py` verified strict separation between verified facts, contradictions, AI interpretations, unanswerable abstentions, and prompt-injection inertness under `MockAIProvider`.
- Route dependency injection fix in `knowledge_handover_routes.py` ensures active `Settings` controls provider selection. `BharatCodeDevProvider` remains gated pending verified official commercial documentation/SLA.

---

## 9. Remaining Defects / Known Risks

1. **PostgreSQL 16 Live RLS Execution (`BLOCKED` on host):** Must be confirmed on first `ubuntu-latest` CI run.
2. **Remote CI Dispatch (`NOT VERIFIED`):** `.github/workflows/ci.yml` has not run on GitHub Actions yet.
3. **Managed OIDC / Real JWKS Flow (`NOT VERIFIED`):** Requires staging IdP integration test.
4. **ClamAV / Object-Storage AV & S3 Integration (`NOT VERIFIED`):** `DevNoOpMalwareScanner` & local disk storage remain active in local dev.
5. **Single-Process In-Memory Rate Limiter:** Must migrate to Redis before horizontal scaling ([KNOWN_ISSUES.md](file:///D:/Projects/INHERIT/docs/KNOWN_ISSUES.md)).
6. **Binary PDF Text Extraction:** Currently stored safely as `stored_pending_binary_extraction` without fabricated text extraction.

---

## 10. Complete Test & Verification Matrix

| Check / Suite | Command Executed (Post-All Code Edits) | Result | Status |
| --- | --- | --- | --- |
| Backend Pytest Suite | `.\.venv\Scripts\python.exe -m pytest -v -rs` | `32 passed, 1 skipped, 1 warning in 29.17s` (`test_live_postgresql_rls_non_superuser_isolation` skipped: `TEST_DATABASE_URL` unset) | **PARTIALLY VERIFIED** |
| Phase 0 AI Grounding Spike | `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | `Phase 0 deterministic validation PASSED.` (`exit code 0`) | **VERIFIED** |
| Local Backup & Restore Round-Trip | `.\.venv\Scripts\python.exe scripts/verify_local_backup_restore.py` | `Backup and restore verified` (`sha256=5ca640...`, `663552` bytes, `exit code 0`) | **VERIFIED** |
| Alembic Migration Round-Trip | Python subprocess `upgrade head -> downgrade base -> upgrade head -> current` on temp SQLite | `20261209_0004 (head)`, `ALEMBIC_ROUNDTRIP=OK` (`exit code 0`) | **VERIFIED** |
| CI Workflow YAML Validation | `yaml.safe_load(open('.github/workflows/ci.yml'))` | `CI_YAML_JOBS= ['backend-and-rls', 'frontend', 'playwright-e2e']` (`exit code 0`) | **VERIFIED** (syntax) |
| Frontend Unit Tests | `npm test` (in `frontend/`) | `1` file, `5 passed` (`4.87s` total) | **VERIFIED** |
| Frontend Production Build | `npm run build` (in `frontend/`) | `tsc -b && vite build`, `1649` modules, `dist/assets/index-Cw5Norri.js 349.19 kB` (`5.80s`, `exit code 0`) | **VERIFIED** |
| Playwright E2E Suite | `npx playwright test --reporter=list` (in `frontend/`) | `11 passed (46.0s)` (`6` Journeys A–F + `5` AuthZ/isolation specs) | **VERIFIED** |
| Live PG 16 RLS / Remote CI / PG Backup Drill | External PG 16 / GitHub Actions / Managed OIDC | Not executable locally (`psql`/`docker`/`gh` unavailable; repo unpushed) | **BLOCKED** / **NOT VERIFIED** |

---

## 11. Changes Made During This Autonomous Cycle

- **Database & RLS:** Created [20261209_0004_rls_self_discovery_policies.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0004_rls_self_discovery_policies.py); updated [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py), [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py), and [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py).
- **CI:** Hardened [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml).
- **Security & Backend API:** Updated [main.py](file:///D:/Projects/INHERIT/backend/app/main.py), [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py), [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py), [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [knowledge_handover_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/knowledge_handover_routes.py), and [test_security_hardening.py](file:///D:/Projects/INHERIT/backend/tests/test_security_hardening.py).
- **Frontend & E2E:** Updated [WorkspacePage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/WorkspacePage.tsx); removed `frontend/e2e/inherit.spec.ts`; added [helpers.ts](file:///D:/Projects/INHERIT/frontend/e2e/helpers.ts), [journeys.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/journeys.spec.ts), and [authorization.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/authorization.spec.ts).
- **Documentation:** Updated [BACKUP_AND_RECOVERY.md](file:///D:/Projects/INHERIT/docs/BACKUP_AND_RECOVERY.md) and [POSTGRESQL_RLS_VERIFICATION.md](file:///D:/Projects/INHERIT/docs/testing/POSTGRESQL_RLS_VERIFICATION.md); created [CI_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/CI_VERIFICATION_REPORT.md), [E2E_QUALITY_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/E2E_QUALITY_REPORT.md), [SECURITY_RELEASE_REVIEW.md](file:///D:/Projects/INHERIT/docs/testing/SECURITY_RELEASE_REVIEW.md), [RECOVERY_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/RECOVERY_VERIFICATION_REPORT.md), [RELEASE_READINESS_ASSESSMENT.md](file:///D:/Projects/INHERIT/docs/RELEASE_READINESS_ASSESSMENT.md), and `docs/AUTONOMOUS_ENGINEERING_REPORT_04.md`.

---

## 12. Recommended External Approval Gates (Before Private Beta)

1. Push `master` to GitHub after human review and require a clean green pass on all 3 CI jobs (`backend-and-rls`, `frontend`, `playwright-e2e`) with `0` skipped PostgreSQL RLS checks.
2. Execute a staging PostgreSQL `pg_dump` / `pg_restore` + S3 bucket restore drill under KMS encryption and `NOSUPERUSER NOBYPASSRLS`.
3. Provision managed OIDC (`RS256`/JWKS) in staging and verify claim mapping + token expiry/issuer/audience enforcement live.
4. Enable production malware scanning (replacing `DevNoOpMalwareScanner`) and Redis-backed rate limiting before scaling beyond single-instance deployment.
5. Obtain verified commercial API terms/rate agreements before enabling an external production LLM provider (`BharatCode` or approved alternative).

---

## 13. Final Engineering Confidence Assessment

**Overall Confidence:** **High for Local MVP Functional Correctness & AuthZ Invariants; Incomplete for Unprovisioned Production Infrastructure.**  
INHERIT's multi-tenant domain isolation, knowledge provenance guarantees, error/rate-limit discipline, and user-facing workflows hold under rigorous automated browser and backend testing (`32` backend tests, `5` frontend unit tests, `11` independent Playwright specs). Completing external Gates G1–G5 will directly establish full production readiness for controlled private beta.
