# INHERIT — RLS & Transaction Security Review 03

**Overall Security Gate Status:** **PARTIALLY VERIFIED**  
*(Application transaction lifecycle, fail-closed `INHERIT_REQUIRE_PG_RLS=1` guard, RBAC boundaries, and rollback isolation **LOCALLY VERIFIED**; live PostgreSQL 16 `NOSUPERUSER NOBYPASSRLS` execution **NOT VERIFIED** until user-approved CI Run `#3`.)*

---

## 1. Audited & Verified Security Invariants (`d02c39d`, `e310c81`, `5416ab3`)

1. **Non-Bypassable CI Gate:** `test_require_pg_rls_rejects_missing_or_sqlite_url` proves `INHERIT_REQUIRE_PG_RLS=1` fails closed (`pytest.fail`) if `TEST_DATABASE_URL` is missing or points to SQLite — CI cannot pass via silent skip.
2. **All 30 Tenant Tables Covered (`32` Total Tables):** Verified directly via `Base.metadata.tables` (`2` global root tables: `organizations`, `users`; `30` tenant tables protected by `ENABLE` + `FORCE ROW LEVEL SECURITY`; `24` composite foreign keys referencing `projects`).
3. **Runtime Role Restriction Query:** `test_live_postgresql_rls_non_superuser_isolation` queries `SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user` on the `app_engine` connection itself (`'inherit_app_rls_test'`, `False`, `False`), not just via the `postgres` admin connection.
4. **Transaction Commit & Context Hygiene:**
   - `TransactionalAPIRoute` (`deps.py`) commits dirty/new ORM objects *before* calling `clear_tenant_context(db)`, preventing empty-GUC `WITH CHECK` failures on flush.
   - `clear_tenant_context(db)` (`session.py`) resets `db.info` unconditionally and guards PostgreSQL `set_config` with `db.in_transaction()` so post-commit cleanup never opens a dangling transaction.
   - Domain exceptions (`403` / `422` tested in `test_app_domain_error_rolls_back_and_clears_context`) and mid-flush exceptions (`500` tested in `test_failed_request_rolls_back_and_preserves_clean_pool`) both roll back cleanly and clear `org_id_ctx`.

---

## 2. Honest Verification Boundary

- **Locally Verified (`5416ab3`):** `39 passed, 1 skipped` pytest, Phase 0 spike, Vitest `5 passed`, Vite build, Alembic SQLite round-trip, and `11` Playwright E2E tests.
- **Not Verified Yet (External Gate):** Live PostgreSQL 16 `FORCE ROW LEVEL SECURITY` execution across all `14` matrix tests (`G1`) and full green remote CI including `playwright-e2e` (`G2`).
