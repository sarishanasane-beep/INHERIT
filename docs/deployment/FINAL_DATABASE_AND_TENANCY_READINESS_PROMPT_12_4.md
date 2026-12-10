# INHERIT — Final Database & Tenant Isolation Readiness (Prompt 12.4)

**Date:** 2026-12-10  
**Implemented Files:** [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py), [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py), [config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py)

---

## 1. PostgreSQL RLS & Unconditional Context Verification

- **`set_tenant_context` & `set_user_context` ([session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py)):** Unconditionally executes `SELECT set_config('app.current_organization_id', :org_id, true)` and `SELECT set_config('app.current_user_id', :user_id, true)` on PostgreSQL connections inside active transactions (`no db.info SQL-skipping cache`, eliminating savepoint/invalidation risks).
- **Transaction Lifecycle (`TransactionalAPIRoute`):** Commits pending writes *before* calling `clear_tenant_context(db)` so `WITH CHECK` policies pass; exceptions trigger `db.rollback()`, contextVar clearing, and `db.close()`.
- **Worker Isolation ([worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py)):** Executes every background job (`extract_source_knowledge` and `scan_document_version`) inside `tenant_transaction(session_factory, organization_id)`, re-verifies active `Project` status and `PROJECT_WRITE_ROLES` membership at execution time, and polls with configurable `WORKER_POLL_INTERVAL_SECONDS=10.0` in staging.
- **Evidence Boundary:** All 30 tenant-owned tables (`TENANT_TABLES`) carry `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` in [20261209_0002_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0002_postgresql_rls.py). Live execution of `test_live_postgresql_rls_non_superuser_isolation` against a `NOSUPERUSER NOBYPASSRLS` role previously passed in CI Run #4 (`48321437801`), **was skipped locally (`TEST_DATABASE_URL` unset)**, and remains **required against live Supabase Supavisor (`5432`) before tester rollout**. SQLite tests never substitute for PostgreSQL RLS verification.

---

## 2. Supavisor Connection Mode & Budget (`<= 15` Free-Plan Session Cap)

Verified against official Supabase Supavisor docs (`2026-12-10`):
- **Selected Mode:** **Supavisor Session Mode (`aws-0-ap-south-1.pooler.supabase.com:5432`)** using `<role>.<project_ref>` usernames (`inherit_app.<project_ref>` runtime `NOSUPERUSER NOBYPASSRLS`; `inherit_migrator.<project_ref>` DDL migrations). Direct `db.<ref>:5432` is IPv6-only (`$4/mo` IPv4 add-on); Transaction Mode (`6543`) breaks `psycopg` 3 named prepared statements and startup `-c statement_timeout` options.
- **Connection Budget (`API + Worker + Migrations + Admin Reserve <= 15`):**
  - `backend` (`--workers 1`): `DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2` -> **`5` max**
  - `worker` (single sequential loop): `WORKER_DB_POOL_SIZE=1`, `WORKER_DB_MAX_OVERFLOW=1` -> **`2` max**
  - `alembic` migrations (`NullPool`): **`1` max** (ephemeral deploys only)
  - `pg_dump` off-peak (`03:00 IST` cron): **`1` max**
  - Admin / Studio reserve: **`6` slots** (`5 + 2 + 1 + 1 = 9 peak simultaneous <= 15`)

---

## 3. Safe Cross-Region Latency Remediation (EU Compute <-> Mumbai DB)

Without adding any permission cache or weakening authorization:
- **Refactored `require_project_member` ([rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py)):** Consolidated `require_org_member`, `require_project_in_org`, and `ProjectMember` lookup into **one** single SQL outer-join query after calling `set_tenant_context` cleanly once — eliminating **3 sequential round-trips per project request** (`4` total where callers omitted redundant `activate_tenant_context`). Preserves exact `404`/`403` failure messages.
- **Refactored `get_project_overview` ([workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py)):** Replaced 4 full-row `.all()` ORM fetches (`Task`, `TechnicalDecision`, `OpenQuestion`, `Document`) with SQL `func.count()` aggregates and dropped the duplicate `activate_tenant_context` call.
- **Post-Edit Measured Impact (`scripts/benchmark_local.py`, SQLite local):**
  - `document_download` dropped **`6.0 -> 4.0`** SQL queries; `knowledge_search` & `knowledge_extract_mock` dropped **`11.0 -> 9.0`**; `assistant_ask_mock` & `handover_create` dropped **`17.0 -> 15.0`**.
  - On PostgreSQL (where each `set_config` executes unconditionally), eliminating redundant calls inside `require_project_member` + `/overview` saves **`~4–5` sequential WAN round-trips (`~600–750 ms` per request at `~131–149 ms` EU↔Mumbai RTT)** with zero risk of stale permissions.
