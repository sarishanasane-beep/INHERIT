# INHERIT — RLS & Transaction Security Review 03

**Overall Security Gate Status:** **PARTIALLY VERIFIED**  
*(Fail-closed PostgreSQL config resolver, non-superuser role checks on runtime engine, transaction lifecycle, and repeatable RLS test isolation **LOCALLY VERIFIED** in `4bc7377`; live PostgreSQL 16 execution awaits CI Run `#4` after push approval.)*

---

## 1. Security Properties Verified (`4bc7377`)

1. **Cached Settings Cannot Bypass `INHERIT_REQUIRE_PG_RLS=1`:** `resolve_postgresql_test_url` ([session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py)) reads `TEST_DATABASE_URL` / `TEST_POSTGRES_URL` dynamically rather than relying on `@lru_cache get_settings()`. Proven locally by populating `get_settings()` cache with a PG URL, clearing env vars, and confirming `test_live_postgresql_rls_non_superuser_isolation` still raises `Failed` (`test_require_pg_rls_rejects_missing_or_sqlite_url`, `3/3` CI-simulated passes).
2. **Restricted Runtime Application Role Proven on Actual API Engine:** `ADMIN_ROLE=('postgres', True, True)` in CI `pg-diag.log` is strictly the admin/migration connection; [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) asserts `SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user` equals `('inherit_app_rls_test', False, False)` on **both** `app_engine` (`SessionLocal()`) and `pg_app.state.session_factory()`.
3. **Zero Security Weakening:** All `30/30` tenant tables retain `ENABLE` + `FORCE ROW LEVEL SECURITY`, `24` composite FKs remain enforced, `INHERIT_REQUIRE_PG_RLS="1"` remains mandatory, and transaction-local context stays preserved through flush/commit (`d02c39d`, `e310c81`).

---

## 2. Explicit Pending Verification

- Live PostgreSQL 16 execution of `test_live_postgresql_rls_non_superuser_isolation` (`G1`) and green remote CI Run `#4` (`G2`) remain pending user approval to push commit `4bc7377` (+ Prompt 09 docs).
