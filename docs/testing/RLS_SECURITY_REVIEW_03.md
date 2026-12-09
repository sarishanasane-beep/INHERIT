# INHERIT — RLS & Transaction Security Review 03

**Overall Security Status (PostgreSQL RLS + Transaction Lifecycle):** **PARTIALLY VERIFIED** (Application transaction semantics, RBAC ordering, rollback isolation, and offline PostgreSQL DDL **VERIFIED**; Live PostgreSQL 16 `NOBYPASSRLS` execution **NOT VERIFIED** until CI Run `#3`)

---

## 1. Security Properties Verified by Code Audit & Local Tests

1. **No Superuser Fallback or Skipped CI RLS:** `test_postgresql_rls.py` creates `inherit_app_rls_test` (`NOSUPERUSER NOBYPASSRLS`), verifies `rolsuper is False` and `rolbypassrls is False`, and calls `pytest.fail` if `TEST_DATABASE_URL` is absent while `INHERIT_REQUIRE_PG_RLS == "1"`.
2. **Transaction-Local GUC Binding (`session.py`):** `set_tenant_context` and `set_user_context` execute `set_config(..., is_local=true)`, preventing cross-request leakage on pooled DB connections.
3. **Commit-Before-Clear Ordering (`deps.py`):** `TransactionalAPIRoute` commits uncommitted ORM mutations *before* `clear_tenant_context(db)`, preventing empty-context flush failures while guaranteeing post-commit metadata cleanup (`db.info.pop(...)`) never opens a new dangling transaction (`db.in_transaction()` guard).
4. **Fail-Closed Rollback & Pool Hygiene (`test_transaction_lifecycle.py`):** Mid-flush exceptions trigger `db.rollback()`, clear `org_id_ctx` + `db.info`, prevent partial persistence, and leave pooled connections clean for subsequent tenants.
5. **User Self-Discovery Without Tenant Leakage (`20261209_0004`):** `organization_members_self_select` and `notifications_self_select/update` apply only when `app.current_organization_id` is `NULL`/empty and match `app.current_user_id`; writes (`INSERT`/`DELETE`) remain strictly organization-scoped.

---

## 2. Explicit Remaining Security Gate

**Live PostgreSQL 16 Execution Pending:** Local SQLite tests verify ORM lifecycle, rollbacks, API/RBAC checks, and Playwright authorization (`37 passed, 1 skipped` + `11 passed`), but SQLite does not evaluate PostgreSQL RLS expressions. **G1** and **G2** remain **PARTIALLY VERIFIED** until Run `#3` completes green in GitHub Actions after user push approval.
