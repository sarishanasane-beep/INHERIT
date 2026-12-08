# PostgreSQL CI & Row-Level Security (RLS) Verification Results

**Repository:** `D:\Projects\INHERIT`  
**Workflow File:** [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml)  
**Test Suite:** [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py)

---

## 1. Local Windows Host Status

| Check | Status | Notes |
| --- | --- | --- |
| Offline PostgreSQL Alembic DDL (`alembic upgrade head --sql`) | **Executed & Passed locally** | Generates `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, composite foreign keys (`fk_integration_connections_org_project`), and `current_setting('app.current_organization_id', true)` |
| Live PostgreSQL 16 RLS (`test_live_postgresql_rls_non_superuser_isolation`) | **Skipped locally (`TEST_DATABASE_URL` unset)** | `psql` and `docker` are not installed on this Windows host; PostgreSQL live execution is explicitly gated on `TEST_DATABASE_URL` rather than faked with SQLite |

---

## 2. GitHub Actions CI Configuration

The workflow in `.github/workflows/ci.yml` defines three jobs:

1. **`backend-and-rls`** (`ubuntu-latest` with `postgres:16` service container):
   - Sets `INHERIT_ENV=test`, `AUTH_PROVIDER_MODE=dev_jwt`, `TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/inherit_test`, and `DATABASE_URL` pointing to PostgreSQL 16.
   - Runs `python -m alembic upgrade head` against live PostgreSQL 16.
   - Executes `python scripts/seed_dev_db.py` twice to prove database seed idempotency on PostgreSQL 16.
   - Executes `python -m pytest -v -rs` and explicitly runs `test_live_postgresql_rls_non_superuser_isolation`, which:
     - Creates non-superuser role `inherit_app_rls_test` with `NOSUPERUSER NOBYPASSRLS` and asserts `rolsuper is False` and `rolbypassrls is False`.
     - Asserts `pg_class.relrowsecurity = true` and `relforcerowsecurity = true` on `projects`, `tasks`, `documents`, `knowledge_facts`, and `handovers`.
     - Proves pooled connections reset transaction-local `app.current_organization_id` cleanly so Org B never reads Org A rows and missing tenant context sees `0` rows.
   - Executes `python scripts/phase0_spike.py`.
2. **`frontend`** (`ubuntu-latest`, Node 22):
   - Runs `npm ci`, `npm test` (Vitest), and `npm run build` (`tsc -b && vite build`).
3. **`playwright-e2e`** (`ubuntu-latest`, `needs: [backend-and-rls, frontend]`):
   - Installs backend dependencies, frontend dependencies, and Playwright Chromium (`--with-deps`), then runs `npx playwright test --reporter=list` against live FastAPI + Vite dev server, uploading traces/screenshots on failure.

---

## 3. Blockers / Honest Scope Note

Because this repository has not been pushed to GitHub and no local PostgreSQL 16 server (`docker` / `psql`) is available on this host, live execution of the PostgreSQL 16 service job on GitHub Actions runners remains **unverified live** until pushed or tested against a PostgreSQL 15/16 instance.
