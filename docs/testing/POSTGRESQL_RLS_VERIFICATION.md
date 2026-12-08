# INHERIT — PostgreSQL Row-Level Security (RLS) Verification Report

**Audit & Verification Scope:** PostgreSQL schema, Alembic migrations (`0001`–`0004`), application session context lifecycle, worker isolation, and RLS test suite  
**Current Overall Status:** **PARTIALLY VERIFIED** (Offline PostgreSQL DDL & schema invariants **VERIFIED**; Live PostgreSQL 15+/16 `NOSUPERUSER NOBYPASSRLS` runtime execution **BLOCKED** on host due to absent PostgreSQL/Docker binaries)

---

## 1. Environment Constraint on Current Host

| Dependency | Local Host Result | Impact |
| --- | --- | --- |
| `psql` / `pg_ctl` / `initdb` | Not installed on `PATH` | Cannot run local PostgreSQL server |
| `docker` | Not installed on `PATH` | Cannot launch local `postgres:16` container |
| `TEST_DATABASE_URL` | Unset in host shell | `test_live_postgresql_rls_non_superuser_isolation` skips unless `INHERIT_REQUIRE_PG_RLS=1` |

SQLite execution is **never** treated as proof of PostgreSQL RLS enforcement. Live PostgreSQL verification is configured to execute automatically in GitHub Actions against `postgres:16` with `INHERIT_REQUIRE_PG_RLS="1"` ([ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml#L11-L45)).

---

## 2. Static & Offline PostgreSQL Audit Findings

### 2.1 Tenant Table Coverage (`32` Total Tables)
Inspection of ORM models ([tenancy.py](file:///D:/Projects/INHERIT/backend/app/models/tenancy.py), [operations.py](file:///D:/Projects/INHERIT/backend/app/models/operations.py)) and [20261209_0002_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0002_postgresql_rls.py) confirms:
- **Global identity/root tables (`2`):** `organizations`, `users`
- **Tenant-owned tables covered by `TENANT_TABLES` (`30`):** Every table carrying `organization_id` is included in `TENANT_TABLES`, receives `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`, and has a tenant isolation policy generated.
- **Composite Foreign Keys:** All `24` non-nullable project-scoped tables enforce composite foreign keys `(["organization_id", "project_id"] -> ["projects.organization_id", "projects.id"])`. The `4` nullable `project_id` tables (`ai_usage_records`, `audit_logs`, `background_jobs`, `notifications`) validate tenant parity at the application/RLS boundary.

### 2.2 Critical `FORCE ROW LEVEL SECURITY` Blockers Found & Fixed
Auditing request execution order under a real non-superuser `NOBYPASSRLS` role revealed two PostgreSQL execution blockers that SQLite could not surface:
1. **Pre-Context Membership Query Deadlock:** `require_org_member` and `require_project_in_org` in [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py) previously queried `OrganizationMember` and `Project` *before* `activate_tenant_context(db, organization_id)` ran. Under PostgreSQL `FORCE ROW LEVEL SECURITY`, querying before setting `app.current_organization_id` would return `0` rows (`403`/`404` on valid requests).
   - **Fix:** Added `set_tenant_context(db, organization_id)` at the entry of both `require_org_member` and `require_project_in_org`.
2. **Pre-Organization Discovery Lockout (`GET /organizations`, `GET/PATCH /notifications`):** `organization_members` and `notifications` previously enforced `organization_id = NULLIF(current_setting('app.current_organization_id', true), '')` for all operations, which would return empty lists when listing a user's organizations before selecting a tenant.
   - **Fix:** Added `set_user_context(db, user_id)` in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) (cleared alongside `app.current_organization_id` in `clear_tenant_context`), invoked inside `get_current_user` in [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py), and created migration [20261209_0004_rls_self_discovery_policies.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0004_rls_self_discovery_policies.py):
     - `organization_members_self_select`: permits reading own rows (`user_id = current_user_id`) **only when** `app.current_organization_id` is unset; writes (`INSERT`/`UPDATE`/`DELETE`) remain strictly org-scoped (`organization_members_tenant_insert/update/delete`).
     - `notifications_self_select` & `notifications_self_update`: permits reading and updating own notifications (`recipient_user_id = current_user_id`) when `app.current_organization_id` is unset; `INSERT` and `DELETE` remain strictly org-scoped (`notifications_tenant_insert/delete`).

---

## 3. PostgreSQL Verification Matrix & Current Status

Test suite: [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py)

| Check ID | Verification Target | Local Host Status | CI (`postgres:16`) Gate |
| --- | --- | --- | --- |
| **PG-01** | Offline Alembic PostgreSQL SQL generation (`alembic upgrade head --sql`): all 30 `TENANT_TABLES` have `ENABLE` + `FORCE ROW LEVEL SECURITY`, `0004` policies, and composite FKs (`test_offline_postgresql_migration_sql_contains_rls_and_fks`) | **VERIFIED** (`PASSED`) | Included in `backend-and-rls` |
| **PG-02** | Alembic SQLite structural round-trip (`0001 -> 0004 -> 0001 -> 0004`) | **VERIFIED** (`PASSED`) | Executed alongside PG test |
| **PG-03** | Live Alembic migration `upgrade head -> downgrade 20261209_0003 -> upgrade head` on PostgreSQL | **BLOCKED** (`SKIPPED`: `TEST_DATABASE_URL` unset) | Required (`INHERIT_REQUIRE_PG_RLS=1`) |
| **PG-04** | Non-superuser `inherit_app_rls_test` role (`rolsuper=False`, `rolbypassrls=False`) + `relrowsecurity`/`relforcerowsecurity` verification on all `30` tables | **BLOCKED** | Required |
| **PG-05** | Missing tenant context fails closed (`0` rows across `projects`, `tasks`, `documents`, `knowledge_facts`, `technical_decisions`, `handovers`, `member_knowledge_cards`, `organization_members`, `notifications`) | **BLOCKED** | Required |
| **PG-06** | Pooled single-connection (`pool_size=1`) context switch (`org-rls-a` vs `org-rls-b`) leaks `0` cross-tenant rows | **BLOCKED** | Required |
| **PG-07** | Cross-tenant `INSERT` rejected by PostgreSQL RLS `WITH CHECK` (`DBAPIError`) | **BLOCKED** | Required |
| **PG-08** | Cross-tenant composite FK rejected (`IntegrityError`) even with tenant context set | **BLOCKED** | Required |
| **PG-09** | `app.current_user_id` self-discovery returns own `organization_members`/`notifications` and `0` rows for other users | **BLOCKED** | Required |
| **PG-10** | Live FastAPI HTTP flow (`create_app(..., init_sqlite_schema=False)`) + `worker.runner.process_single_job` isolation under `NOBYPASSRLS` | **BLOCKED** | Required |

---

## 4. Exact Exit Gate Required Before Beta

Before PostgreSQL RLS can transition from **PARTIALLY VERIFIED** to **VERIFIED**, one live run of:
```bash
INHERIT_REQUIRE_PG_RLS=1 TEST_DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/inherit_test" pytest -v -rs backend/tests/test_postgresql_rls.py
```
must pass cleanly with `0` skipped tests against PostgreSQL 15+/16 (via GitHub Actions `backend-and-rls` or a dedicated PostgreSQL host).
