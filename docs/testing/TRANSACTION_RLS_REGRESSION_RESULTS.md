# INHERIT — Transaction & RLS Regression Test Results

**Local Test Files Audited / Added:**
- [test_tenancy_and_migrations.py](file:///D:/Projects/INHERIT/backend/tests/test_tenancy_and_migrations.py)
- [test_transaction_lifecycle.py](file:///D:/Projects/INHERIT/backend/tests/test_transaction_lifecycle.py)
- [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py)

---

## 1. Regression Coverage Matrix (Prompt 07 Section 8 Criteria A–M)

| Criterion | Description | Test Coverage | Verification Environment & Status |
| --- | --- | --- | --- |
| **A** | Tenant context survives until pending ORM writes have been flushed | `test_transactional_route_preserves_tenant_context_until_commit_flush` (`before_flush` hook on `OrganizationMember`) | **VERIFIED** locally on SQLite (`PASSED`); live PG 16 **NOT VERIFIED** until CI Run `#3` |
| **B** | Tenant-owned inserts succeed with active context | `test_full_mvp_knowledge_and_handover_journey`, `test_transaction_commit_precedes_response_and_cleanup_starts_no_tx`, `test_live_postgresql_rls_non_superuser_isolation` | API/SQLite **VERIFIED**; live PG 16 **NOT VERIFIED** |
| **C** | Inserts/queries without valid tenant context fail closed | `set_tenant_context` non-empty `ValueError` + `test_live_postgresql_rls_non_superuser_isolation` (Matrix check 1: `0` rows on 9 tables) | Offline SQL + guard **VERIFIED**; live PG 16 **NOT VERIFIED** |
| **D** | Cross-tenant inserts & reads rejected | `test_composite_fk_prevents_cross_org_project_link`, `test_cross_tenant_isolation_and_privacy_boundaries`, `test_live_postgresql_rls_non_superuser_isolation` (Matrix checks 2–4) | Composite FK + API **VERIFIED**; live PG `WITH CHECK` **NOT VERIFIED** |
| **E** | Successful request commits before response sent | `test_transaction_commit_precedes_response_and_cleanup_starts_no_tx` (verifies committed row in independent session) | **VERIFIED** (`PASSED`) |
| **F** | Failed request rolls back database changes | `test_failed_request_rolls_back_and_preserves_clean_pool` (`before_flush` exception -> `500` + `Task` absent) | **VERIFIED** (`PASSED`) |
| **G** | Exceptions do not leave dirty transactions or context state | `test_failed_request_rolls_back_and_preserves_clean_pool` (`org_id_ctx.get() is None`, clean rollback) | **VERIFIED** (`PASSED`) |
| **H** | Failed request cannot poison next request on reused pool | `test_failed_request_rolls_back_and_preserves_clean_pool` (`POST` Org B task succeeds immediately after Org A mid-flush crash) | **VERIFIED** (`PASSED`) |
| **I** | Org A connection cannot expose data to Org B | `test_live_postgresql_rls_non_superuser_isolation` (Matrix check 2: `pool_size=1, max_overflow=0`) | Live PG 16 **NOT VERIFIED** (`SKIPPED` locally) |
| **J** | User-scoped and org-scoped contexts do not interfere | `test_user_context_non_tenant_routes_and_notification_flush_order` (`Notification` flush sees `user_id`), `test_live_postgresql_rls_non_superuser_isolation` (Matrix check 5) | Local API/flush **VERIFIED**; live PG `0004` policy **NOT VERIFIED** |
| **K** | Worker transactions establish and clean up tenant context | `test_user_context_non_tenant_routes_and_notification_flush_order`, `test_health_readiness_and_worker_reliability` | Local SQLite **VERIFIED**; live PG worker check **NOT VERIFIED** |
| **L** | Cleanup does not accidentally start an uncommitted transaction | `test_transaction_commit_precedes_response_and_cleanup_starts_no_tx` (`assert db.in_transaction() is False` before/after `clear_tenant_context`) | **VERIFIED** (`PASSED`) |
| **M** | Non-tenant / read-only / health routes operate cleanly | `test_user_context_non_tenant_routes_and_notification_flush_order` (`/api/v1/health`, `/api/v1/ready`, `/api/v1/auth/me`) | **VERIFIED** (`PASSED`) |

---

## 2. Exact Latest Local Run Output

- **Pytest (`.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests`):** **`37 passed, 1 skipped, 1 warning in 37.30s`** (`test_live_postgresql_rls_non_superuser_isolation` skipped because `TEST_DATABASE_URL` is unset on this Windows host).
- **Phase 0 Spike:** `Phase 0 deterministic validation PASSED.` (`exit code 0`).
- **Vitest (`npm test`):** `5 passed` (`4.41s`).
- **Vite Build (`npm run build`):** `1649` modules transformed in `8.52s` (`dist/assets/index-C6rZ8c4v.js 349.71 kB`, `exit code 0`).
- **Playwright E2E (`npx playwright test --reporter=list`):** **`11 passed (57.6s)`**.
