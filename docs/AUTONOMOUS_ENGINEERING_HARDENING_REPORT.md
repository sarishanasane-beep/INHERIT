# INHERIT — Autonomous Engineering Hardening Report

## 1. Executive Summary
Following a line-by-line audit of baseline commits `f6e4da5` and `57e23c5` at `D:\Projects\INHERIT`, all identified high- and medium-severity security, data-integrity, worker, and frontend workflow defects were resolved and verified. Core backend tests (`30 passed, 1 skipped`), Phase 0 deterministic validation, Alembic migration `0001`–`0003` round-trips, frontend Vitest integration tests (`4 passed`), and TypeScript + Vite production builds all pass cleanly. External infrastructure gates (live PostgreSQL RLS execution, managed OIDC tenant, and commercial BharatCode agreement) remain documented as explicit **BLOCKED** items.

## 2. Repository and Git Status
- **Repository:** `D:\Projects\INHERIT` (clean non-OneDrive local drive; original OneDrive copy untouched).
- **Branch:** `master`
- **Baseline Commits:** `f6e4da5` (Phase 0 foundation), `57e23c5` (MVP foundation). (See final response for new hardening commit hash.)

## 3. Actual Code Audit Findings
Documented in [docs/testing/ENGINEERING_HARDENING_AUDIT.md](testing/ENGINEERING_HARDENING_AUDIT.md):
- Missing composite FK on `IntegrationConnection`.
- Missing cross-tenant user assignment validation on task, open question, and Code Map endpoints.
- `create_app` did not fail closed on misconfigured production `dev_jwt` auth at startup; `deps.py` ignored `app.state.settings` when custom `Settings` were injected.
- `Handover` routes lacked `version.handover_id == handover_id` cross-binding checks and stale/superseded version approval guards.
- Upload pipeline lacked PDF magic-byte (`%PDF-`) / JSON validation and storage cleanup on DB error.
- SSRF validator omitted port/query/fragment checks and DNS private-IP resolution checks.
- Frontend tabs lacked task status updates, decision creation, question resolution, knowledge search/corrections, Code Map registration, handover generation/approvals, and an ErrorBoundary.
- Worker omitted active project write-access re-verification and correlation logging.

## 4. Critical Security Findings
No unmitigated Critical defects remain in application code; all High-severity security gaps (`[A-1]`–`[A-7]`) were fixed in this session. Live PostgreSQL RLS execution remains **BLOCKED** by host database absence.

## 5. Fixes Implemented
- `backend/app/models/operations.py` & `backend/migrations/versions/20261209_0003_hardening_constraints_and_indexes.py`: Added `fk_integration_connections_org_project` composite FK and lookup indexes.
- `backend/app/security/auth.py` & `backend/app/api/deps.py`: Required `exp`/`sub` claims, `verify_nbf`, `user.is_active` check, and `get_app_settings` bound to `app.state.settings`.
- `backend/app/main.py` & `backend/app/api/v1/core_routes.py`: Fail-closed auth validation at boot, `try/finally` `request_id_ctx` cleanup, and `/api/v1/ready` readiness endpoint.
- `backend/app/security/uploads.py`, `backend/app/integrations/storage.py`, `backend/app/services/document_service.py`: Added `.pdf`/`%PDF-` and `.json` validation plus `delete_bytes` rollback cleanup.
- `backend/app/security/url_safety.py`, `backend/app/integrations/github_public.py`: Added port/query/fragment rejection and `assert_public_dns_resolution`.
- `backend/app/api/v1/workspace_routes.py`: Added `_verify_org_user_reference` and bounded pagination on task listing.
- `backend/app/services/handover_service.py` & `backend/app/api/v1/knowledge_handover_routes.py`: Enforced handover-version cross-binding, `superseded` transitions, stale-version approval rejection, and project-member grant checks.
- `backend/app/ai/retrieval/keyword_search.py`: Replaced substring matching with word-boundary tokenization + stopword exclusion.
- `worker/runner.py`: Added `cancel_tenant_job`, active write-membership re-verification, and correlation logging.
- `frontend/src/`: Added `ErrorBoundary`, `VITE_API_BASE_URL` env config, `401` auto-logout, full interactive workspace mutations, and mocked API E2E Vitest coverage.

## 6. Backend Verification
Verified via `.\.venv\Scripts\python.exe -m pytest -v` (**30 passed, 1 skipped**).

## 7. Database Verification
Alembic `0001 -> 0002 -> 0003 -> base -> head` succeeded cleanly on SQLite; composite FK `IntegrityError` verified via `test_composite_fk_prevents_cross_org_project_link`.

## 8. PostgreSQL RLS Status
**BLOCKED for live execution** (`psql`/`docker` unavailable on host). Offline PostgreSQL DDL generation verified (`test_offline_postgresql_migration_sql_contains_rls_and_fks PASSED`), and live `NOBYPASSRLS` test suite + GitHub Actions `postgres:16` CI workflow are ready (`backend/tests/test_postgresql_rls.py`, `.github/workflows/ci.yml`). See [POSTGRESQL_RLS_VERIFICATION.md](testing/POSTGRESQL_RLS_VERIFICATION.md).

## 9. Authentication Verification
Verified fail-closed production guard, expired/missing-`exp`/`alg=none`/inactive-user rejection, and frontend `sessionStorage` + `401` logout. See [AUTHENTICATION_SECURITY_REVIEW.md](testing/AUTHENTICATION_SECURITY_REVIEW.md).

## 10. Tenant Isolation Results
Verified cross-org, cross-project, cross-org user assignment, org-owner non-member, viewer escalation, private AI chat privacy, and incoming-member grant isolation. See [TENANT_ISOLATION_TEST_MATRIX.md](testing/TENANT_ISOLATION_TEST_MATRIX.md).

## 11. API Coverage
Full endpoint inventory documented in [API_COVERAGE_MATRIX.md](testing/API_COVERAGE_MATRIX.md).

## 12. Frontend Functionality
React SPA fully wired to `/api/v1` for login, orgs, projects, overview, tasks (create + edit status), documents (upload), knowledge (search + extract + correction request), assistant (grounded Q&A + share), decisions (create + list), questions (create + status update), Code Map (register + list), and handovers (generate + review versions + approve). Verified by 4 Vitest tests and `tsc -b && vite build`.

## 13. Knowledge Engine Evaluation
100% precision, cross-project isolation, and abstention accuracy on synthetic retrieval & Phase 0 benchmarks. See [KNOWLEDGE_ENGINE_EVALUATION.md](ai/KNOWLEDGE_ENGINE_EVALUATION.md).

## 14. Handover Workflow Evaluation
All 4 dispositions, immutable approvals, unavailable-member route, stale-version rejection, expiry, and revocation verified. See [HANDOVER_WORKFLOW_TESTS.md](testing/HANDOVER_WORKFLOW_TESTS.md).

## 15. Upload and SSRF Security
Verified in [DOCUMENT_SECURITY_REVIEW.md](testing/DOCUMENT_SECURITY_REVIEW.md) and [EXTERNAL_INTEGRATION_SECURITY.md](testing/EXTERNAL_INTEGRATION_SECURITY.md).

## 16. Background Job Reliability
Verified in [BACKGROUND_JOB_RELIABILITY.md](testing/BACKGROUND_JOB_RELIABILITY.md).

## 17. AI Provider Readiness
`MockAIProvider` active; `BharatCodeDevProvider` restricted strictly to dev/test until commercial terms are verified. See [AI_PROVIDER_READINESS.md](ai/AI_PROVIDER_READINESS.md).

## 18. Test Results
- Backend Pytest: **30 passed, 0 failed, 1 skipped** (`29.91s`)
- Phase 0 Runner: **Passed** (exit code `0`)
- Alembic Migration Round-Trip: **Passed** (exit code `0`)
- Frontend Vitest: **4 passed, 0 failed** (`4.10s`)
- Frontend `tsc -b && vite build`: **Passed** (exit code `0`, `4.69s`)

## 19. Skipped Tests and Reasons
- `backend/tests/test_postgresql_rls.py::test_live_postgresql_rls_non_superuser_isolation` (**SKIPPED**): `TEST_DATABASE_URL not set: live PostgreSQL RLS verification requires PostgreSQL 15+.`

## 20. External Blockers
1. PostgreSQL 15+ / Docker / Redis unavailable on host.
2. Official BharatCode commercial licensing & endpoint verification pending.
3. Managed OIDC tenant (Clerk/Auth0/Supabase) & production S3/ClamAV/Email unprovisioned.

## 21. Remaining Defects / Deferred Items
- Binary PDF text extraction (`stored_pending_binary_extraction`), Redis-backed distributed rate limiting, and standalone worker daemon loop.

## 22. Local Startup Instructions
See [docs/LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md) and [scripts/verify_all.ps1](../scripts/verify_all.ps1).

## 23. Beta Readiness Assessment
**NOT READY for external users until external infrastructure gates pass.** See [docs/BETA_READINESS_REPORT.md](BETA_READINESS_REPORT.md).

## 24. Recommended Next Engineering Task
Provision a PostgreSQL 15+ database (locally via Docker Desktop or managed dev DB), set `TEST_DATABASE_URL`, execute `pytest backend/tests/test_postgresql_rls.py -v` to verify live `NOBYPASSRLS` enforcement, and provision a managed OIDC auth tenant for staging deployment.
