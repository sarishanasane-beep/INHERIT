# INHERIT — PostgreSQL 16 Integration Results

**Overall Gate G1 Status:** **PARTIALLY VERIFIED**  
*(CI Run `#3` (`48318193486`) ran `38 passed, 2 failed` due to Failure A dual-module `monkeypatch` + Failure B same-PID `409 Conflict` slug collision on `test_live_postgresql_rls_non_superuser_isolation`; both fixed locally in `4bc7377` and awaiting user push approval for CI Run `#4`.)*

---

## 1. Run #3 (`48318193486`) Observed PostgreSQL 16 History (Preserved)

- **PostgreSQL 16 service startup, `alembic upgrade head`, `seed_dev_db.py` x2, and `pg-diag.log`:** **`success`** (`ADMIN_ROLE=('postgres', True, True)`).
- **Pytest Suite (`40` collected):** `38 passed, 2 failed, 1 warning`:
  - **Failure A:** `test_require_pg_rls_rejects_missing_or_sqlite_url` (`backend/tests/test_postgresql_rls.py:99`, `Failed: DID NOT RAISE`).
  - **Failure B:** `test_live_postgresql_rls_non_superuser_isolation` (`backend/tests/test_postgresql_rls.py:431`, `assert 409 == 201`).

---

## 2. Exact Root Causes Established & Fixed (`4bc7377`)

1. **Failure A Root Cause:** `pyproject.toml` sets `pythonpath = ["."]` with no `backend/tests/__init__.py`, so pytest imports `test_postgresql_rls.py` as top-level module `test_postgresql_rls`. Calling `monkeypatch.setattr("backend.tests.test_postgresql_rls.IS_PG_CONFIGURED", False)` patched a *second* module copy (`backend.tests.test_postgresql_rls`), leaving `test_postgresql_rls.IS_PG_CONFIGURED == True` in CI and causing `test_live_postgresql_rls_non_superuser_isolation()` to execute against `postgres:16` without raising `pytest.fail`.
2. **Failure B Root Cause:** Because Failure A accidentally executed `test_live_postgresql_rls_non_superuser_isolation()` inside the same pytest process first, it already inserted organization slug `pg-live-{os.getpid()}`. When pytest next executed `test_live_postgresql_rls_non_superuser_isolation` in the same PID, `POST /api/v1/organizations` hit `409 Conflict` (`Organization slug already exists.`).
3. **Corrections Implemented (`4bc7377`):**
   - Added pure dynamic resolver `resolve_postgresql_test_url` in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) reading `TEST_DATABASE_URL` / `TEST_POSTGRES_URL` and `INHERIT_REQUIRE_PG_RLS` at call time (`get_settings()` cache cannot mask cleared env; rejects missing, SQLite, MySQL/HTTP, and invalid PG URLs).
   - Updated [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) to use `uuid.uuid4().hex[:12]` `run_tag` for every API user email, org slug, project slug, task title, and worker `idempotency_key`, plus explicit `SELECT current_user, rolsuper, rolbypassrls` assertions on both `app_engine` (`PG_APP_ROLE`) and `pg_app.state.session_factory()`.

---

## 3. Local Post-Fix Verification (`4bc7377`)

- **Repeated Failure A CI Simulation (`TEST_DATABASE_URL=postgresql+psycopg://...`, `INHERIT_REQUIRE_PG_RLS=1`):** `3/3` runs **`PASSED`**.
- **Full Backend Pytest:** **`39 passed, 1 skipped, 1 warning in 41.06s`** (`test_live_postgresql_rls_non_superuser_isolation` skipped locally because `TEST_DATABASE_URL` is unset on this Windows host; `psql`/`docker` absent).
- **Live PostgreSQL 16 + Restricted Role Execution Status:** **NOT VERIFIED** locally — pending user-approved push of `4bc7377` for CI Run `#4`.
