# INHERIT — Autonomous Engineering Report 09
## Resolution of CI Run #3 PostgreSQL Failures (Failure A & Failure B)

**Run Investigated:** `48318193486` (Run `#3`, commit `ec203c103a7cb0643c5864381147d41e0d5bb6c5`)  
**Canonical Release Tracker:** [RELEASE_GATE_TRACKER.md](file:///D:/Projects/INHERIT/docs/RELEASE_GATE_TRACKER.md) *(note: canonical path is `docs/RELEASE_GATE_TRACKER.md`)*

---

## 1. Failure A Root Cause (`test_require_pg_rls_rejects_missing_or_sqlite_url`)

- **Observed Error (Run `#3`):** `backend/tests/test_postgresql_rls.py:99` -> `Failed: DID NOT RAISE`.
- **Root Cause Proven:**
  1. [pyproject.toml](file:///D:/Projects/INHERIT/pyproject.toml#L26-L28) defines `pythonpath = ["."]` with `testpaths = ["backend/tests"]` and `backend/tests/` contains no `__init__.py`, so pytest imports the test file as top-level module **`test_postgresql_rls`**.
  2. Calling `monkeypatch.setattr("backend.tests.test_postgresql_rls.IS_PG_CONFIGURED", False)` imported a **separate module instance** (`backend.tests.test_postgresql_rls`) and patched that second module's `IS_PG_CONFIGURED`, leaving `IS_PG_CONFIGURED == True` inside `test_postgresql_rls.test_live_postgresql_rls_non_superuser_isolation.__globals__` when `TEST_DATABASE_URL` was set in CI.
  3. Consequently, calling `test_live_postgresql_rls_non_superuser_isolation()` inside `pytest.raises(...)` did NOT fail — it actually executed the entire live PostgreSQL 16 integration test and returned normally (`DID NOT RAISE`).

## 2. Failure B Root Cause (`test_live_postgresql_rls_non_superuser_isolation`)

- **Observed Error (Run `#3`):** `backend/tests/test_postgresql_rls.py:431` -> `assert 409 == 201` on `POST /api/v1/organizations`.
- **Root Cause Proven:**
  - `test_require_pg_rls_rejects_missing_or_sqlite_url` (Failure A) executed **first** and inadvertently ran `test_live_postgresql_rls_non_superuser_isolation()` to completion in the same worker process (`os.getpid()`), committing organization slug `pg-live-{os.getpid()}`.
  - When pytest ran `test_live_postgresql_rls_non_superuser_isolation` immediately afterward in the **same PID** against the same CI database, `POST /api/v1/organizations` reused `pg-live-{os.getpid()}` and hit `core_routes.py:155` (`409 Conflict: Organization slug already exists.`).
  - Separately, using `os.getpid()` made the fixture non-repeatable across multiple runs in the same worker/database.

---

## 3. Exact Corrections Implemented (`4bc7377`)

- **[session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py):** Added `resolve_postgresql_test_url(test_database_url=None, require_pg_rls=None)` reading `TEST_DATABASE_URL` / `TEST_POSTGRES_URL` and `INHERIT_REQUIRE_PG_RLS` dynamically at call time (never cached at import time or bypassed by `@lru_cache get_settings()`), rejecting missing URLs (when required), SQLite URLs, non-PostgreSQL schemes, and PostgreSQL URLs missing host or DB name.
- **[test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py):**
  - Replaced import-time `TEST_POSTGRES_URL` / `IS_PG_CONFIGURED` globals with `resolve_postgresql_test_url()`.
  - Rewrote `test_require_pg_rls_rejects_missing_or_sqlite_url` to test the pure `resolve_postgresql_test_url` validator directly, verify `get_settings()` cache invalidation cannot mask cleared env vars, and use `monkeypatch.delenv` / `monkeypatch.setenv` cleanly without dual-module paths.
  - Replaced `os.getpid()` identifiers with per-run `run_tag = uuid.uuid4().hex[:12]` for API user emails (`pguser-{run_tag}`, `pgmember2-{run_tag}`, `pgother-{run_tag}`), organization slug (`pg-live-{run_tag}`), project slug (`pg-proj-{run_tag}`), task title, and worker `idempotency_key` (`pg-rls-job-{run_tag}`), plus explicit role privilege verification (`SELECT current_user, rolsuper, rolbypassrls`) on both `app_engine` and `pg_app.state.session_factory()`.

---

## 4. Regression & Verification Results (Post-`4bc7377`)

| Verification Check | Result | Scope / Notes |
| --- | --- | --- |
| Failure A CI Simulation (`TEST_DATABASE_URL` + `INHERIT_REQUIRE_PG_RLS=1`, x3) | **`1 passed` x 3** (`1.57s`, `1.52s`, `1.47s`) | Proves `monkeypatch.delenv` & dynamic check fail closed even when CI PG env vars are active |
| Full Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests`) | **`39 passed, 1 skipped, 1 warning in 41.06s`** (`PYTEST_EXIT=0`) | `test_live_postgresql_rls_non_superuser_isolation` skipped locally (`TEST_DATABASE_URL` unset) |
| Phase 0 Validation Runner (`scripts/phase0_spike.py`) | **`PASSED`** (`SPIKE_EXIT=0`) | Verified locally |
| Alembic Migration Round-Trip (Temp SQLite) | `20261209_0004 (head)`, `ALEMBIC_ROUNDTRIP=OK` | Schema portability check |
| CI Workflow YAML (`yaml.safe_load`) | `YAML_OK jobs= ['backend-and-rls', 'frontend', 'playwright-e2e']` | Verified locally |
| Frontend Vitest (`npm test`) | **`5 passed`** (`3.93s`, `VITEST_EXIT=0`) | Verified locally |
| Frontend TypeScript + Vite Build (`npm run build`) | `1649` modules, `4.24s`, `dist/assets/index-C6rZ8c4v.js 349.71 kB` (`BUILD_EXIT=0`) | Verified locally |
| Playwright E2E (`npx playwright test --reporter=list`) | **`11 passed (45.3s)`** (`PW_EXIT=0`) | 6 journeys + 5 AuthZ/privacy tests verified locally |
| Live PostgreSQL 16 Integration (`test_live_postgresql_rls_non_superuser_isolation`) | **NOT VERIFIED** locally | Awaits user approval to push `4bc7377` (+ docs commit) for CI Run `#4` |

---

## 5. Application Role Verification Boundary

- Run `#3` diagnostic `ADMIN_ROLE=('postgres', True, True)` was explicitly produced by the CI setup diagnostic step (`pg-diag.log`), **not** the application runtime role.
- Actual application-connection role verification (`PG_APP_ROLE=(inherit_app_rls_test, rolsuper=False, rolbypassrls=False)` on `app_engine` and `pg_app.state.session_factory()`) is asserted inside `test_live_postgresql_rls_non_superuser_isolation` and awaits CI Run `#4` execution.

---

## 6. Remaining Blockers & Next Action

- **G1 / G2 (`PARTIALLY VERIFIED`):** Approve pushing `master` (`4bc7377` + Prompt 09 docs commit) to `origin/master` to run CI Run `#4` (`backend-and-rls`, `frontend`, `playwright-e2e`) and prove live PostgreSQL 16 `NOBYPASSRLS` + `3x` repeatability cleanly.
- **G3–G5:** Staging PG + S3 restore drill, live managed OIDC IdP, and `ClamAVMalwareScanner` + commercial AI DPA remain open external gates.
