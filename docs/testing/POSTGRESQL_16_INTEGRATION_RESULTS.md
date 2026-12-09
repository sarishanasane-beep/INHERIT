# INHERIT — PostgreSQL 16 Integration Results

**Overall Gate G1 Status:** **PARTIALLY VERIFIED**  
*(CI Run `48311571454` verified PostgreSQL 16 service readiness, Alembic `0001`–`0004` upgrade, and double seed idempotency; live `NOSUPERUSER NOBYPASSRLS` pytest completion on `postgres:16` remains **NOT VERIFIED** pending approval to push `d02c39d`..`5416ab3`.)*

---

## 1. Local Workstation Infrastructure Check

| Binary / Resource | Local Result | Implication |
| --- | --- | --- |
| `psql` / `pg_ctl` / `initdb` | `False` | No local PostgreSQL installation |
| `docker` | `False` | Cannot spin up local `postgres:16` container |
| `C:\Program Files\PostgreSQL` / `*postgres*` service | `False` | GitHub Actions (`ubuntu-24.04` + `postgres:16` service) is the authoritative PG 16 verification target |

---

## 2. Recomputed Schema & Migration Audit (Verified From Source Metadata)

Computed directly via `Base.metadata.tables` and migration `20261209_0002_postgresql_rls.py`:
- **Total ORM tables:** `32`
- **Global root tables (`organization_id` intentionally absent):** `2` (`organizations`, `users`)
- **Tenant-owned tables (`organization_id` present):** `30` (`MISSING_FROM_RLS=set()`, `EXTRA_IN_RLS=set()`)
- **Composite foreign keys (`['organization_id', 'project_id'] -> projects`):** `24`
- **Migration Chain (`0001`–`0004`):** SQLite structural round-trip `upgrade head -> downgrade base -> upgrade head -> current` passed locally (`20261209_0004 (head)`, `ALEMBIC_ROUNDTRIP=OK`). Offline PostgreSQL SQL check (`test_offline_postgresql_migration_sql_contains_rls_and_fks`) **PASSED**.

---

## 3. Observed GitHub Actions Run #2 (`48311571454`) vs. Expanded Matrix (`5416ab3`)

- **Run `#2` (`48311571454`, commit `7fc7e30`):**
  - `Initialize containers` (`postgres:16` + `pg_isready -U postgres -d inherit_test`): **CI VERIFIED** (`success`)
  - `Run Alembic migrations on PostgreSQL 16` (`python -m alembic upgrade head`): **CI VERIFIED** (`success`)
  - `Verify idempotent seed against PostgreSQL 16` (`seed_dev_db.py` x2): **CI VERIFIED** (`success`)
  - `Run full pytest suite`: **FAILED** (`exit code 1`); `Original Run #2 root cause not conclusively established because its raw pytest traceback was unavailable` (`403` REST / `Sign in to view logs`).
- **Expanded Tests 1–14 & Runtime Role Proof Added in `5416ab3` ([test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py)):**
  - Directly asserts on the `app_engine` (`SessionLocal()`) restricted connection: `SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user` -> `('inherit_app_rls_test', False, False)` plus `SELECT version()`.
  - Adds cross-tenant `UPDATE` (`rowcount == 0`) & `DELETE` (`rowcount == 0`), empty/invalid context checks, PostgreSQL `pool_size=1` mid-transaction rollback & cleanup, live FastAPI uncommitted ORM flush (`POST /organizations`, `/projects`, `/members`, `/notifications/{id}/read`, `/tasks`), same-org private AI conversation isolation (`403`), real worker `extract_source_knowledge` cross-tenant `not_found` + valid-org `succeeded`, and fail-closed `test_require_pg_rls_rejects_missing_or_sqlite_url`.
  - **Current Execution Status:** `test_require_pg_rls_rejects_missing_or_sqlite_url` & `test_offline_postgresql_migration_sql_contains_rls_and_fks` **PASSED** locally (`LOCALLY VERIFIED`); `test_live_postgresql_rls_non_superuser_isolation` **SKIPPED** locally (`TEST_DATABASE_URL` unset) and awaits push approval for CI execution.
