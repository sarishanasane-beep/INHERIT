# INHERIT — Autonomous Engineering Report 08
## Prompt 08 Audit, Expanded PostgreSQL RLS Matrix, CI Diagnostics & Push Approval Gate

**Overall Release Gate Status:** **PARTIAL — TESTS PASS, EXTERNAL VERIFICATION PENDING**

---

## 1. Executive Summary

All Phase A–I local engineering audits, transaction lifecycle checks, schema/policy recomputations, fail-closed CI gate verification, 14-case PostgreSQL RLS integration test expansion, CI failure diagnostics hardening, and complete local verification suites (`39 passed, 1 skipped` backend tests, Phase 0 spike, Vitest `5 passed`, Vite build, Alembic round-trip, and Playwright `11 passed`) are complete in `D:\Projects\INHERIT`.

Per **Phase J — GitHub Push Approval Gate**, **nothing has been pushed** beyond `origin/master` (`7fc7e30`). Live PostgreSQL 16 execution of `test_live_postgresql_rls_non_superuser_isolation` remains **NOT VERIFIED** until you approve pushing the local recovery commits to trigger CI Run `#3`.

---

## 2. Phase-by-Phase Evidence Summary

- **Phase A (Preflight Verified):** Started clean at `57bcdb38b8f5d2989d1f7a929a09488f1480191a` (`[ahead 4]` of `origin/master` `7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0`; linear ancestry `7fc7e30 -> d02c39d -> 43a7a2d -> e310c81 -> 57bcdb3`).
- **Phase B (Run `48311571454` Evidence):** Re-confirmed `GET /actions/jobs/148329815910/logs` returns HTTP `403` unauthenticated (`gh` CLI absent). Recorded explicitly: `Original Run #2 root cause not conclusively established because its raw pytest traceback was unavailable.`
- **Phase C & D (Transaction & Schema Recomputed Directly From Code):**
  - `32` ORM tables total (`2` global: `organizations`, `users`; `30` tenant tables covered 1:1 by `TENANT_TABLES` with `ENABLE` + `FORCE ROW LEVEL SECURITY`; `24` composite FKs `['organization_id', 'project_id'] -> projects`).
  - Audited `TransactionalAPIRoute`, `get_db`, `set_tenant_context`, `set_user_context`, `clear_tenant_context`, and worker `tenant_transaction`: confirmed `d02c39d` + `e310c81` commit dirty/new ORM objects *before* `clear_tenant_context`, avoid post-commit idle transactions (`db.in_transaction()` guard), and roll back cleanly on both flush failures (`500`) and domain `AppError` rejections (`403`).
- **Phase E, F & H (`5416ab3` Improvements):**
  - [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py): Added `test_require_pg_rls_rejects_missing_or_sqlite_url`, runtime connection check `SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user` on `app_engine`, cross-tenant `UPDATE`/`DELETE` checks (`rowcount == 0`), empty/invalid context checks, PG `pool_size=1` rollback + reuse isolation, FastAPI uncommitted flush + dirty `Notification` update + private AI `403`, and real worker `extract_source_knowledge` execution.
  - [test_transaction_lifecycle.py](file:///D:/Projects/INHERIT/backend/tests/test_transaction_lifecycle.py): Added `test_app_domain_error_rolls_back_and_clears_context`.
  - [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml): Added sanitized `alembic-migrate.log`, `pg-diag.log` (`SELECT version()` + role flags, zero credentials), `backend-junit.xml`, `backend-pytest.log` preserving exit code (`set -o pipefail`), and run/attempt-scoped artifact names (`backend-failure-diagnostics-${{ github.run_id }}-${{ github.run_attempt }}`, `playwright-failure-artifacts-${{ github.run_id }}-${{ github.run_attempt }}`).

---

## 3. Release Gate Questionnaire (Questions 1–18 Answered Honestly)

1. **Is the local working tree clean?** Yes (`nothing to commit` once this Prompt 08 docs commit completes).
2. **Are the four expected Prompt 07 commits intact?** Yes (`d02c39d`, `43a7a2d`, `e310c81`, `57bcdb3` verified intact with exact parent chain).
3. **Was the original Run #2 failure root cause established?** **No** — `Original Run #2 root cause not conclusively established because its raw pytest traceback was unavailable.` (`TransactionalAPIRoute` pre-commit clear was identified via code audit and fixed locally in `d02c39d` / `e310c81`.)
4. **Does the current transaction lifecycle preserve tenant context through commit/rollback?** **Yes** (`LOCALLY VERIFIED` via `before_flush`, rollback, and domain error regression tests; live PG confirmation awaits CI Run `#3`).
5. **Are all tenant-owned tables protected by RLS?** **Yes by code & offline SQL DDL** (`30/30` tenant tables have `ENABLE` + `FORCE ROW LEVEL SECURITY`; live PG confirmation awaits CI Run `#3`).
6. **Does the application role have `NOSUPERUSER`?** **Configured in test (`rolsuper = False`) — NOT VERIFIED live yet** (`test_live_postgresql_rls_non_superuser_isolation` skipped locally).
7. **Does the application role have `NOBYPASSRLS`?** **Configured in test (`rolbypassrls = False`) — NOT VERIFIED live yet**.
8. **Did the real PostgreSQL 16 isolation tests execute?** **No** (`SKIPPED` locally due to absent PG/Docker; Run `#2` Step 8 failed before verified completion).
9. **Did cross-tenant read and write attempts fail correctly?** **LOCALLY VERIFIED** via SQLite API/composite FK + Playwright isolation specs; **NOT VERIFIED** against live PostgreSQL 16 RLS yet.
10. **Did connection pool reuse preserve isolation?** **LOCALLY VERIFIED** (`test_failed_request_rolls_back_and_preserves_clean_pool`); PG `pool_size=1` check awaits CI Run `#3`.
11. **Did worker isolation tests pass?** **LOCALLY VERIFIED** (`test_health_readiness_and_worker_reliability`, `test_user_context_non_tenant_routes_and_notification_flush_order`); PG worker test awaits CI Run `#3`.
12. **Did all backend tests pass?** **All 39 runnable non-PG tests PASSED (`39 passed, 1 skipped` in `37.66s`)**; `1` skipped (`test_live_postgresql_rls_non_superuser_isolation` due to unset `TEST_DATABASE_URL`).
13. **Did Phase 0 pass?** **Yes (`LOCALLY VERIFIED`, `exit code 0`)**.
14. **Did frontend tests and production build pass?** **Yes** (`Vitest 5 passed` in `3.90s`; `Vite build` succeeded in `4.21s`; `frontend` also passed remotely in CI Run `#2`).
15. **Did all Playwright journeys pass?** **Yes locally (`11 passed in 45.2s`)**; skipped remotely in CI Run `#2`.
16. **Did GitHub Actions complete successfully?** **No** — Run `#2` (`48311571454`) failed at `backend-and-rls` Step 8; new commits await push approval for Run `#3`.
17. **Does the GitHub Actions run correspond to the exact current commit?** **No** — `origin/master` is at `7fc7e30`, while local `master` is ahead with unpushed commits (`d02c39d`, `43a7a2d`, `e310c81`, `57bcdb3`, `5416ab3`, plus Prompt 08 docs).
18. **Are any release blockers outstanding?** **Yes:** Gate **G1** (live PG 16 `NOBYPASSRLS` verification), Gate **G2** (green remote CI Run `#3`), Gate **G3** (staging PG + S3 restore drill), Gate **G4** (live OIDC IdP), Gate **G5** (real `S3ObjectStorage` + `ClamAVMalwareScanner` + commercial AI vendor terms).

---

## 4. Phase J Push Approval Gate Summary (STOPPED — Awaiting User Permission)

- **Remote HEAD (`origin/master`):** `7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0`
- **Local HEAD (before/after Prompt 08 docs commit):** `5416ab3e9fff856908029c2ceb707395a666b544` + Prompt 08 docs commit
- **Why Safe to Push:** Working tree clean, zero secrets added, security/RLS/CI-fail-closed guarantees strictly strengthened, `39` non-PG backend tests + Phase 0 + Vitest + Vite build + `11` Playwright specs all passed after last code edit, and `backend-failure-diagnostics-<run_id>-<run_attempt>` now captures complete diagnostics if CI still hits any PG-specific issue.
- **Next Step:** Grant explicit permission (`git push origin master`) to execute CI Run `#3` and close Gates **G1** and **G2**.
