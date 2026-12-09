# INHERIT — Live PostgreSQL 16 & RLS Execution Results (Run #2 Audit)

**Overall Live PostgreSQL RLS Gate Status (`G1`):** **PARTIALLY VERIFIED** (**NOT VERIFIED** for full `NOSUPERUSER NOBYPASSRLS` pass)

---

## 1. What Was Genuinely Verified Against Live PostgreSQL 16 in CI Run `#2`

| Component / Stage | Observed CI Step (`48311571454`) | Status | Notes |
| --- | --- | --- | --- |
| PostgreSQL 16 service container startup & health check (`pg_isready -U postgres -d inherit_test`) | Step 2: `Initialize containers` | **VERIFIED** (`success`) | Container started and became healthy |
| Full Alembic migration chain (`0001`–`0004`) on live PostgreSQL 16 | Step 6: `python -m alembic upgrade head` | **VERIFIED** (`success`) | Applied initial schema, RLS `ENABLE`/`FORCE`, composite FKs, and `0004` self-discovery policies cleanly |
| Synthetic demo seed + idempotent re-run on PostgreSQL 16 | Step 7: `python scripts/seed_dev_db.py` x2 | **VERIFIED** (`success`) | Executed twice against PostgreSQL 16 without constraint/duplication failure |

---

## 2. What Failed or Remained Unverified in Run `#2`

| Check Target | CI Step 8 (`python -m pytest -v -rs backend/tests`) | Status | Explanation |
| --- | --- | --- | --- |
| Full pytest execution (`INHERIT_REQUIRE_PG_RLS="1"`) | Step 8 `completed` / **`failure`** (`exit code 1`) | **NOT VERIFIED** (Failed) | Test suite exited `1`; unauthenticated REST (`403`) and GitHub UI (`Sign in to view logs`) prevented reading raw pytest stdout directly |
| `test_live_postgresql_rls_non_superuser_isolation` (`rolsuper=false`, `rolbypassrls=false`, missing context `0` rows, cross-tenant denial, pooled reuse, self-discovery, FastAPI HTTP, worker) | Executed inside Step 8 | **NOT VERIFIED** | Either failed (see root-cause defect found in `TransactionalAPIRoute` below) or aborted during Step 8 |

---

## 3. Root-Cause PostgreSQL `FORCE ROW LEVEL SECURITY` Defect Found & Fixed Locally

Static and transactional inspection of [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py) and [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) identified a deterministic failure in `test_live_postgresql_rls_non_superuser_isolation` (`Matrix check 6`, `pg_client.post("/api/v1/organizations", ...)`):

1. `create_organization` in [core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py) called `activate_tenant_context(db, org.id)` and added `OrganizationMember` and `AuditLog` ORM objects without an explicit `db.flush()`.
2. `TransactionalAPIRoute` (`deps.py`) previously invoked `clear_tenant_context(db)` **before** `db.commit()`, resetting `app.current_organization_id` to `''` prior to SQLAlchemy flushing the uncommitted `INSERT`s.
3. Under PostgreSQL 16 with `inherit_app_rls_test` (`NOSUPERUSER NOBYPASSRLS`) and `FORCE ROW LEVEL SECURITY`, flushing `organization_members` / `audit_logs` with an empty `app.current_organization_id` fails `WITH CHECK` (`InsufficientPrivilege`), breaking `POST /organizations` (`500`).
4. **Fix committed locally in `d02c39d`:** Reordered `TransactionalAPIRoute` to `db.commit()` *before* `clear_tenant_context(db)`, updated `clear_tenant_context` in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) to check `db.in_transaction()`, and added regression test `test_transactional_route_preserves_tenant_context_until_commit_flush` (`34 passed, 1 skipped` locally).

**Verification Boundary:** Live PostgreSQL 16 re-execution of `test_live_postgresql_rls_non_superuser_isolation` against commit `d02c39d` awaits user sign-in to check Run `#2` logs / approval to push `master` for CI Run `#3`.
