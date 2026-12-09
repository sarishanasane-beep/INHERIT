# INHERIT — CI Failure Analysis 03 (Runs #2 & #3 Investigation)

**Latest Remote Run Inspected:** `48318193486` (Run `#3`, commit `ec203c103a7cb0643c5864381147d41e0d5bb6c5`)  
**URL:** https://github.com/sarishanasane-beep/INHERIT/actions/runs/48318193486

---

## 1. Preserved CI Failure History

- **Run `#2` (`48311571454`, `7fc7e30`):** `frontend` passed; `backend-and-rls` failed at Step 8; raw logs inaccessible (`403` / `Sign in to view logs`).
- **Run `#3` (`48318193486`, `ec203c1`):** `frontend` (`148353234004`) passed; `backend-and-rls` (`148353234578`) passed Steps 1–7 (`postgres:16`, Python `3.12`, `alembic upgrade head`, `seed_dev_db.py` x2, `pg-diag.log`), failed Step 8 with **`38 passed, 2 failed, 1 warning`** (`test_require_pg_rls_rejects_missing_or_sqlite_url` + `test_live_postgresql_rls_non_superuser_isolation`), and uploaded `backend-failure-diagnostics-48318193486-1`; `playwright-e2e` skipped.

---

## 2. Run #3 Exact Root Causes & Remediation (`4bc7377`)

| Failure | Line & Error Observed | Proven Root Cause | Fix Implemented |
| --- | --- | --- | --- |
| **Failure A** (`test_require_pg_rls_rejects_missing_or_sqlite_url`) | `test_postgresql_rls.py:99` (`Failed: DID NOT RAISE`) | `monkeypatch.setattr("backend.tests.test_postgresql_rls.IS_PG_CONFIGURED", False)` patched a duplicate module namespace (`backend.tests.test_postgresql_rls`), leaving pytest's active `test_postgresql_rls.IS_PG_CONFIGURED == True` in CI so the live PG test ran without raising. | Replaced import-time globals with dynamic `resolve_postgresql_test_url` in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) + `monkeypatch.delenv` & pure helper unit tests in [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py). |
| **Failure B** (`test_live_postgresql_rls_non_superuser_isolation`) | `test_postgresql_rls.py:431` (`assert 409 == 201`) | Because Failure A accidentally executed the live test first in the same process (`os.getpid()`), slug `pg-live-{os.getpid()}` already existed when Failure B ran in the same worker/DB, returning `409 Conflict`. | Replaced `os.getpid()` slugs/keys with `uuid.uuid4().hex[:12]` `run_tag` for users, org slug, project slug, tasks, and worker `idempotency_key`, making repeated runs against the same seeded DB conflict-free. |

- **CI Workflow Verification (`.github/workflows/ci.yml`):** Preserves `ubuntu-24.04`, Python `3.12`, `postgres:16`, `INHERIT_REQUIRE_PG_RLS="1"`, `backend-failure-diagnostics-${{ github.run_id }}-${{ github.run_attempt }}`, and `playwright-e2e` dependency. Node.js 20 deprecation warnings remain non-blocking and separate.
