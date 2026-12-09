# INHERIT — Autonomous Engineering Report 07
## PostgreSQL RLS Recovery, Transaction Lifecycle Audit & CI Stabilization

---

## 1. Local and Remote Git State
- **Active Repository:** `D:\Projects\INHERIT` (archived OneDrive copy untouched)
- **Remote `origin`:** `https://github.com/sarishanasane-beep/INHERIT.git`
- **Remote `origin/master`:** `7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0` (`fix(ci): use stable Ubuntu runner and Python 3.12 selector`)
- **Local `master` Status:** Ahead of `origin/master` with unpushed local recovery commits (`d02c39d`, `43a7a2d`, `e310c81`, plus Prompt 07 docs commit). No unapproved push performed.

## 2. Commit Graph and Unpushed Commits
Observed linear ancestry before Prompt 07 docs commit (`7fc7e30 -> d02c39d -> 43a7a2d -> e310c81`):
- `e310c81d95d52f6dc3e1b7b170ca5f50db4dd32d` — `test(rls): harden transaction cleanup and add CI pytest failure diagnostics` *(unpushed)*
- `43a7a2dd89c8d05c64e7b1c3f858a2cf2272b703` — `docs(ci): add GitHub Actions run 02 analysis and update release gates` *(unpushed)*
- `d02c39d9835576dd9f3848305673fc2bf968fe9c` — `fix(rls): commit transactional ORM writes before clearing tenant context` *(unpushed)*
- `7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0` — `(origin/master)` `fix(ci): use stable Ubuntu runner and Python 3.12 selector`

## 3. Whether Raw Run `48311571454` Logs Were Accessible
- **No — `BLOCKED` without repository sign-in:** `gh` CLI is not installed, `GH_TOKEN`/`GITHUB_TOKEN` are unset, unauthenticated REST `/actions/jobs/148329815910/logs` returns `403`, and GitHub browser UI shows `Sign in to view logs`. Exact pytest stdout from Run `#2` Step 8 cannot be independently observed here and is never fabricated.

## 4. Exact Observed CI Failure Facts (`48311571454`)
- `frontend` (`148329815308`): `completed` / **`success`** (`npm ci`, `npm test`, `npm run build`).
- `backend-and-rls` (`148329815910`): `completed` / **`failure`** — Steps 1–7 (`ubuntu-24.04`, `postgres:16`, Python `3.12`, `pip install`, `alembic upgrade head`, `seed_dev_db.py` x2) **`success`**; Step 8 (`Run full pytest suite`) **`failure`** (`Process completed with exit code 1.`); Step 9 (`phase0_spike.py`) **`skipped`**.
- `playwright-e2e` (`148330363806`): `completed` / **`skipped`** (upstream dependency `backend-and-rls` failed).

## 5. Transaction Lifecycle Before and After the Fix
- **Before (`7fc7e30`):** `TransactionalAPIRoute` (`backend/app/api/deps.py`) executed `clear_tenant_context(db)` *before* `db.commit()`, wiping `app.current_organization_id` & `app.current_user_id` prior to SQLAlchemy flushing un-flushed ORM writes (`OrganizationMember`, `AuditLog`, `Notification.is_read` updates). Post-commit `clear_tenant_context(db)` in `finally:` also ran `SELECT set_config(...)` outside an active transaction, triggering SQLAlchemy autobegin before `db.close()`.
- **After (`d02c39d` + `e310c81`):** `TransactionalAPIRoute` runs `db.commit()` **first** (flushing while transaction-local GUCs are active; PostgreSQL `is_local=true` auto-resets GUCs at `COMMIT`) and then calls `clear_tenant_context(db)`; `clear_tenant_context` (`session.py`) only executes `SELECT set_config(...)` when `db.in_transaction()` is `True`; `get_db` normal exit checks `if db.in_transaction():` before committing.

## 6. Root Cause, With Supporting Code References
- `TransactionalAPIRoute.custom_route_handler` in [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py#L25-L36) cleared transaction-local context before `db.commit()` flushed un-flushed inserts in routes such as `create_organization` ([core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py#L165-L179)) and dirty updates in `mark_notification_read` ([core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py#L651-L653)). Detailed in [TRANSACTION_LIFECYCLE_AUDIT.md](file:///D:/Projects/INHERIT/docs/testing/TRANSACTION_LIFECYCLE_AUDIT.md).

## 7. Regression Tests Added
- [test_tenancy_and_migrations.py](file:///D:/Projects/INHERIT/backend/tests/test_tenancy_and_migrations.py): `test_transactional_route_preserves_tenant_context_until_commit_flush` (in `d02c39d`)
- [test_transaction_lifecycle.py](file:///D:/Projects/INHERIT/backend/tests/test_transaction_lifecycle.py) (in `e310c81`):
  - `test_transaction_commit_precedes_response_and_cleanup_starts_no_tx`
  - `test_failed_request_rolls_back_and_preserves_clean_pool`
  - `test_user_context_non_tenant_routes_and_notification_flush_order`

## 8. PostgreSQL Version Used
- **CI Service:** `postgres:16` (`PARTIALLY VERIFIED` — container started cleanly and ran Steps 6–7; local host has no `psql` or `docker`).

## 9. Exact Role Attributes
- **Local Verification:** **`NOT VERIFIED`** on host (no local PG); **CI Run `#2`:** **`NOT VERIFIED`** (Step 8 stdout blocked). Intended test assertion in [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py#L133-L138) checks `rolsuper=False` and `rolbypassrls=False` on `inherit_app_rls_test`.

## 10. Live RLS Test Result (`test_live_postgresql_rls_non_superuser_isolation`)
- **CI Run `#2`:** **`NOT VERIFIED`** (Step 8 exited `1`, raw logs inaccessible without GitHub sign-in).
- **Local Host:** `SKIPPED` (`TEST_DATABASE_URL not set`); offline PostgreSQL SQL check `test_offline_postgresql_migration_sql_contains_rls_and_fks` **`PASSED`** (`VERIFIED`).

## 11. Migration Results
- **Live PostgreSQL 16 (`upgrade head`, Run `#2` Step 6):** **`VERIFIED`** (`success`).
- **Alembic Downgrade/Re-upgrade inside Step 8 (`20261209_0004 -> 20261209_0003 -> head`):** **`NOT VERIFIED`** in Run `#2` (awaits Run `#3`).

## 12. Seed Idempotency Results
- **Live PostgreSQL 16 (`scripts/seed_dev_db.py` x2, Run `#2` Step 7):** **`VERIFIED`** (`success`).

## 13. Backend Test Results (Post-`e310c81`)
- **`.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests`:** **`37 passed, 1 skipped, 1 warning in 37.30s`** (`test_live_postgresql_rls_non_superuser_isolation` skipped locally) — **`PARTIALLY VERIFIED`** (SQLite/API **VERIFIED**; live PG RLS **NOT VERIFIED** locally).
- **`.\.venv\Scripts\python.exe scripts/phase0_spike.py`:** `Phase 0 deterministic validation PASSED.` (`exit code 0`) — **`VERIFIED`**.

## 14. Frontend Test Results (Post-`e310c81`)
- **CI Run `#2` (`frontend` job):** **`VERIFIED`** (`success`).
- **Local `npm test` (Vitest):** **`5 passed`** (`4.41s`) — **`VERIFIED`**.
- **Local `npm run build` (`tsc -b && vite build`):** **`1649` modules**, **`8.52s`**, `dist/assets/index-C6rZ8c4v.js 349.71 kB` (`exit code 0`) — **`VERIFIED`**.

## 15. Playwright Test Results (Post-`e310c81`)
- **CI Run `#2` (`playwright-e2e` job):** **`NOT VERIFIED`** (`skipped` upstream).
- **Local `npx playwright test --reporter=list`:** **`11 passed (57.6s)`** (`6` journeys + `5` AuthZ/privacy specs) — **`VERIFIED`**.

## 16. Files Changed Across Recovery Work (`d02c39d`..`HEAD`)
- Code/Test/CI: [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py), [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [test_tenancy_and_migrations.py](file:///D:/Projects/INHERIT/backend/tests/test_tenancy_and_migrations.py), [test_transaction_lifecycle.py](file:///D:/Projects/INHERIT/backend/tests/test_transaction_lifecycle.py), [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml)
- Reports: [RELEASE_GATE_TRACKER.md](file:///D:/Projects/INHERIT/docs/RELEASE_GATE_TRACKER.md), `docs/testing/GITHUB_ACTIONS_RUN_02_REPORT.md`, `docs/testing/LIVE_POSTGRESQL_RLS_RESULTS.md`, `docs/CI_FAILURE_ANALYSIS_02.md`, `docs/AUTONOMOUS_ENGINEERING_REPORT_06.md`, `docs/testing/TRANSACTION_LIFECYCLE_AUDIT.md`, `docs/testing/TRANSACTION_RLS_REGRESSION_RESULTS.md`, `docs/testing/POSTGRESQL_16_INTEGRATION_RESULTS.md`, `docs/testing/CI_FAILURE_ANALYSIS_03.md`, `docs/testing/RLS_SECURITY_REVIEW_03.md`, `docs/AUTONOMOUS_ENGINEERING_REPORT_07.md`.

## 17. New Local Commit Hashes (Unpushed)
- `d02c39d9835576dd9f3848305673fc2bf968fe9c` (`fix(rls): commit transactional ORM writes before clearing tenant context`)
- `43a7a2dd89c8d05c64e7b1c3f858a2cf2272b703` (`docs(ci): add GitHub Actions run 02 analysis and update release gates`)
- `e310c81d95d52f6dc3e1b7b170ca5f50db4dd32d` (`test(rls): harden transaction cleanup and add CI pytest failure diagnostics`)
- Plus local Prompt 07 documentation commit recorded after this file.

## 18. Remaining Risks and Blockers
- **G1 / G2 (`PARTIALLY VERIFIED`):** Live PostgreSQL 16 `NOBYPASSRLS` pass & full green CI (`playwright-e2e` included) remain unverified until Run `#3` executes; raw Run `#2` Step 8 logs also remain inaccessible without GitHub sign-in.
- **Node.js 20 Deprecation Warnings:** Non-blocking warning in CI (`actions/checkout@v4`, `actions/setup-python@v5`, etc.).
- **G3–G5 (`PARTIALLY VERIFIED` / `NOT VERIFIED`):** Staging PostgreSQL + S3 backup drill, live OIDC IdP, `ClamAVMalwareScanner`, and verified commercial AI vendor terms remain external blockers.

## 19. Exact Next User Action
1. Optionally inspect Run `#2` Step 8 logs while signed in at `https://github.com/sarishanasane-beep/INHERIT/actions/runs/48311571454/job/148329815910` (note: future CI failures will also upload `backend-failure-diagnostics`).
2. Explicitly approve pushing local `master` (`git push origin master`) so GitHub Actions Run `#3` tests commits `d02c39d` + `e310c81` live on PostgreSQL 16 and runs `playwright-e2e`.
