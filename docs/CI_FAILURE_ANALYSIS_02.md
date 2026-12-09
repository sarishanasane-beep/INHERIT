# INHERIT — CI Failure Analysis (Run #2: `48311571454`)

**Failed Job:** `backend-and-rls` (`148329815910`)  
**Failed Step:** Step 8 (`Run full pytest suite (fails if live PostgreSQL RLS test is skipped)`) — `Process completed with exit code 1.`  
**Run URL:** https://github.com/sarishanasane-beep/INHERIT/actions/runs/48311571454

---

## 1. Confirmed Resolution of Run #1 Issue
Switching `backend-and-rls` and `playwright-e2e` to `runs-on: ubuntu-24.04` and `python-version: "3.12"` in commit `7fc7e30` completely resolved the Run `#1` blocker:
- Python `3.12` installed cleanly (`success`).
- `postgres:16` started and passed health checks (`success`).
- `pip install -r requirements.txt` succeeded (`success`).
- `python -m alembic upgrade head` and `python scripts/seed_dev_db.py` (twice) succeeded against PostgreSQL 16 (`success`).

---

## 2. Step 8 Failure Diagnosis & Visibility Constraint

- **Direct Observation:** GitHub check-run annotations returned `Process completed with exit code 1.` on Step 8 (`python -m pytest -v -rs backend/tests`). Unauthenticated log download (`/actions/jobs/148329815910/logs`) returned HTTP `403`, and browser viewing required GitHub sign-in (`Sign in to view logs`).
- **Root-Cause Defect Diagnosed in Codebase:** Inspecting the exact code exercised under PostgreSQL `NOSUPERUSER NOBYPASSRLS` (`test_live_postgresql_rls_non_superuser_isolation` -> `pg_client.post("/api/v1/organizations")`) revealed a genuine PostgreSQL `FORCE ROW LEVEL SECURITY` transaction-ordering bug in [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py):
  - `TransactionalAPIRoute` executed `clear_tenant_context(db)` *before* `db.commit()`.
  - Because `SessionLocal` uses `autoflush=False`, uncommitted ORM writes (`OrganizationMember`, `AuditLog`) flushed *after* `app.current_organization_id` had been cleared to `''`, violating PostgreSQL RLS `WITH CHECK` policies under `NOBYPASSRLS`.

---

## 3. Remediation Applied Locally (Unpushed — Awaiting Approval)

- **Commit:** `d02c39d9835576dd9f3848305673fc2bf968fe9c` (`fix(rls): commit transactional ORM writes before clearing tenant context`)
  1. [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py): Commit `db.commit()` before `clear_tenant_context(db)` inside `TransactionalAPIRoute`.
  2. [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py): Guard PostgreSQL `set_config` cleanup in `clear_tenant_context` with `db.in_transaction()`.
  3. [test_tenancy_and_migrations.py](file:///D:/Projects/INHERIT/backend/tests/test_tenancy_and_migrations.py): Added `test_transactional_route_preserves_tenant_context_until_commit_flush` (verifying via SQLAlchemy `before_flush` that `session.info["organization_id"]` remains set when ORM inserts flush on commit).
- **Local Verification After Fix:** `34 passed, 1 skipped` (backend pytest), `phase0_spike.py` exit `0`, Vitest `5 passed`, Vite build exit `0`, Playwright `11 passed (48.2s)`.
- **Node.js 20 Deprecation Warnings:** Still present for `actions/checkout@v4` and `actions/setup-python@v5` (non-blocking). Leave as a separate maintenance task after Gate `G1`/`G2` stabilize.
