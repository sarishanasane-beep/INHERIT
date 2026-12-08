# INHERIT — PostgreSQL Row-Level Security (RLS) Verification Status

## Verification Matrix

| Check | Status | Notes |
|---|---|---|
| RLS policies implemented in Alembic migration (`20261209_0002_postgresql_rls.py`) | **IMPLEMENTED** | Enables and forces RLS on all 30 tenant-owned tables using `NULLIF(current_setting('app.current_organization_id', true), '')`. |
| RLS migration inspected & offline SQL reviewed | **INSPECTED** | Verified `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and `WITH CHECK` policies across all tenant tables. |
| RLS tested against live PostgreSQL | **NOT VERIFIED (BLOCKED)** | `psql`, PostgreSQL, and `docker` are not installed on the current Windows host (`SQLite` tests do NOT verify RLS). |
| RLS tested using non-superuser `NOBYPASSRLS` role | **NOT VERIFIED (BLOCKED)** | Automated test `test_live_postgresql_rls_non_superuser_isolation` in `backend/tests/test_postgresql_rls.py` is ready and skips cleanly until `TEST_DATABASE_URL` is configured. |

## How to Run Live PostgreSQL Verification

```powershell
# Example using a local or CI PostgreSQL 15+ database
$env:TEST_DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/inherit_test"
.\.venv\Scripts\python.exe -m pytest backend/tests/test_postgresql_rls.py -v
```

CI configuration in `.github/workflows/ci.yml` includes a `postgres:16` service container configured to execute `test_postgresql_rls.py` automatically on GitHub Actions.
