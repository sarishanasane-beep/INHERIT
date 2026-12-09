# INHERIT — PostgreSQL 16 Integration Results

**Overall Gate G1 Status:** **PARTIALLY VERIFIED** (PostgreSQL 16 initialization, Alembic `0001`–`0004` upgrade, and double seed idempotency **VERIFIED** in GitHub Actions Run `48311571454`; Live `NOSUPERUSER NOBYPASSRLS` pytest completion **NOT VERIFIED** locally or remotely yet)

---

## 1. Local Workstation Infrastructure Check

| Binary / Resource | Local Result | Implication |
| --- | --- | --- |
| `psql` / `pg_ctl` / `initdb` | `False` | No local PostgreSQL installation |
| `docker` | `False` | Cannot spin up local `postgres:16` container |
| `C:\Program Files\PostgreSQL` / `*postgres*` service | `False` | GitHub Actions (`ubuntu-24.04` + `postgres:16` service) is the authoritative PG 16 environment |

---

## 2. Observed GitHub Actions Run #2 (`48311571454`) PostgreSQL 16 Facts

- **PostgreSQL Service Image (`ci.yml`):** `postgres:16` (`POSTGRES_DB=inherit_test`, `--health-cmd "pg_isready -U postgres -d inherit_test"`).
- **Step 2 (`Initialize containers`):** **`success`** — PostgreSQL 16 started and passed readiness checks.
- **Step 6 (`Run Alembic migrations on PostgreSQL 16`):** **`success`** — `python -m alembic upgrade head` applied `20261209_0001`, `20261209_0002`, `20261209_0003`, and `20261209_0004` onto live PostgreSQL 16.
- **Step 7 (`Verify idempotent seed against PostgreSQL 16`):** **`success`** — `python scripts/seed_dev_db.py` ran twice consecutively against `postgres:16` without duplication or constraint errors.
- **Step 8 (`Run full pytest suite` with `INHERIT_REQUIRE_PG_RLS="1"`):** **`failure`** (`Process completed with exit code 1.`). Exact role privilege check output (`rolsuper=false`, `rolbypassrls=false` on `inherit_app_rls_test`) and per-test summary inside Step 8 remain **NOT VERIFIED** because raw logs require GitHub authentication (`403` via REST API; `Sign in to view logs` in browser).

---

## 3. Role & Policy Design Prepared for Live Verification (`test_postgresql_rls.py`)

- Connects initially via admin `TEST_DATABASE_URL`, verifies `alembic upgrade head -> downgrade 20261209_0003 -> upgrade head`.
- Creates non-superuser role `inherit_app_rls_test` (`NOSUPERUSER NOBYPASSRLS`) and explicitly asserts `SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'inherit_app_rls_test'` returns `(False, False)`.
- Verifies all `30` tables in `TENANT_TABLES` have `relrowsecurity=True` and `relforcerowsecurity=True`.
- Verifies missing context (`0` rows), pooled `pool_size=1` org isolation, cross-tenant `INSERT` rejection (`DBAPIError`), composite FK rejection (`IntegrityError`), `app.current_user_id` self-discovery, FastAPI HTTP org flow (fixed by `d02c39d` / `e310c81`), and `worker.runner.process_single_job` tenant isolation.
- Enforces `INHERIT_REQUIRE_PG_RLS == "1"` fail-on-skip guard so CI cannot skip this test.
