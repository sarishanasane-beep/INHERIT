# INHERIT — Transaction & RLS Regression Test Results

**Test Suites Verified (`5416ab3`):**
- [test_tenancy_and_migrations.py](file:///D:/Projects/INHERIT/backend/tests/test_tenancy_and_migrations.py)
- [test_transaction_lifecycle.py](file:///D:/Projects/INHERIT/backend/tests/test_transaction_lifecycle.py)
- [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py)

---

## 1. Measured Local Verification Results (Post-All Code Edits)

| Suite / Command | Exact Result | Status |
| --- | --- | --- |
| Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests`) | **`39 passed, 1 skipped, 1 warning in 37.66s`** (`PYTEST_EXIT=0`; `test_live_postgresql_rls_non_superuser_isolation` skipped solely because `TEST_DATABASE_URL` is unset on host) | **LOCALLY VERIFIED** *(live PG skipped)* |
| Phase 0 Grounding Spike (`scripts/phase0_spike.py`) | **`Phase 0 deterministic validation PASSED.`** (`SPIKE_EXIT=0`) | **LOCALLY VERIFIED** |
| Alembic Migration Round-Trip (Temp SQLite) | `0001 -> 0004 -> 0001 -> 0004 (head)`, `ALEMBIC_ROUNDTRIP=OK` (`exit code 0`) | **LOCALLY VERIFIED** *(portable schema structure only)* |
| CI Workflow YAML (`yaml.safe_load`) | `YAML_OK jobs= ['backend-and-rls', 'frontend', 'playwright-e2e']` | **LOCALLY VERIFIED** |
| Frontend Vitest (`npm test`) | **`5 passed`** (`3.90s`, `VITEST_EXIT=0`) | **LOCALLY VERIFIED** |
| Frontend Build (`npm run build`) | `1649` modules transformed, `4.21s`, `dist/assets/index-C6rZ8c4v.js 349.71 kB` (`BUILD_EXIT=0`) | **LOCALLY VERIFIED** |
| Playwright E2E (`npx playwright test --reporter=list`) | **`11 passed (45.2s)`** (`PW_EXIT=0`; 6 Journeys A–F + 5 AuthZ/privacy specs) | **LOCALLY VERIFIED** |

---

## 2. Regression Scenarios Verified Locally

- `test_transactional_route_preserves_tenant_context_until_commit_flush` (verifies `before_flush` session tenant context during `POST /organizations` `commit()`)
- `test_transaction_commit_precedes_response_and_cleanup_starts_no_tx` (verifies cross-session visibility immediately on HTTP return and `db.in_transaction() is False` after `clear_tenant_context`)
- `test_failed_request_rolls_back_and_preserves_clean_pool` (verifies mid-flush `500` rolls back partial `Task`, resets `org_id_ctx`, and leaves pool healthy for Org B)
- `test_user_context_non_tenant_routes_and_notification_flush_order` (verifies `/api/v1/health`, `/api/v1/ready`, `/api/v1/auth/me`, dirty `Notification` user-context preservation through flush, and worker `tenant_transaction`)
- `test_app_domain_error_rolls_back_and_clears_context` (verifies `403` `ForbiddenError` rolls back and clears `org_id_ctx`)
- `test_require_pg_rls_rejects_missing_or_sqlite_url` (verifies `INHERIT_REQUIRE_PG_RLS=1` fails closed on missing or non-PostgreSQL URLs)
