# INHERIT — GitHub Actions CI Verification Report

**Workflow Inspected:** [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml)  
**Overall CI Status:** **PARTIALLY VERIFIED** (Workflow syntax, fail-on-skip guard, and local job equivalents **VERIFIED**; Actual GitHub-hosted runner execution **NOT VERIFIED** — no GitHub push/dispatch performed locally)

---

## 1. Workflow Architecture & Fixes Applied

[ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml) triggers on `pull_request` and `push` to `[main, master]` with three jobs:

| Job | Runner & Services | Steps & Assertions |
| --- | --- | --- |
| `backend-and-rls` | `ubuntu-latest` + `postgres:16` service (`inherit_test`) | Python `3.12.10`, `pip install -r requirements.txt`, `alembic upgrade head`, double idempotent `seed_dev_db.py`, `python -m pytest -v -rs backend/tests` with `INHERIT_REQUIRE_PG_RLS: "1"`, `phase0_spike.py` |
| `frontend` | `ubuntu-latest` (`working-directory: frontend`) | Node `22` (`npm` cache), `npm ci`, `npm test`, `npm run build` |
| `playwright-e2e` | `ubuntu-latest`, `needs: [backend-and-rls, frontend]` | Python `3.12.10`, Node `22`, `pip install -r requirements.txt`, `npm ci`, `npx playwright install chromium --with-deps`, `npx playwright test --reporter=list` (`INHERIT_PYTHON=python`), uploads `frontend/test-results` + `frontend/playwright-report` on failure |

### Key CI Hardening Changes Applied
1. **Corrected PostgreSQL health-check target:** Updated `--health-cmd` from bare `pg_isready -U postgres` to `pg_isready -U postgres -d inherit_test` so the runner waits until the target database is initialized before running Alembic.
2. **Prevented silent RLS skip in CI:** Set `INHERIT_REQUIRE_PG_RLS: "1"` in `backend-and-rls` env and switched pytest invocation to `python -m pytest -v -rs backend/tests`. In [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py#L96-L102), if `TEST_DATABASE_URL` is missing/unconfigured while `INHERIT_REQUIRE_PG_RLS == "1"`, `pytest.fail(...)` aborts CI instead of silently skipping live PostgreSQL RLS verification.

---

## 2. Verification Breakdown (Local Syntax/Simulation vs Remote Execution)

| Check | Outcome | Status | Notes |
| --- | --- | --- | --- |
| YAML schema parse (`yaml.safe_load`) | `CI_YAML_JOBS= ['backend-and-rls', 'frontend', 'playwright-e2e']` (`exit code 0`) | **VERIFIED** | Valid YAML structure and job keys |
| Python, Node, Alembic, seed & E2E command parity | `32 passed, 1 skipped` locally (live PG RLS skipped cleanly without `TEST_DATABASE_URL`); `phase0_spike.py` `exit 0`; `npm test` `5 passed`; `npm run build` `exit 0`; Playwright `11 passed (46.0s)` | **PARTIALLY VERIFIED** | Equivalent commands verified on Windows SQLite/local stack |
| Live PostgreSQL 16 service container steps (`alembic upgrade head`, idempotent `seed_dev_db.py`, `INHERIT_REQUIRE_PG_RLS=1 pytest`) | Cannot execute on host (`docker`, `psql`, `gh` unavailable) | **BLOCKED** | Must pass on first remote CI run |
| GitHub Actions remote runner dispatch & green badge observation | Repository kept strictly local per policy (no remote push) | **NOT VERIFIED** | Requires user authorization to push to GitHub |

---

## 3. Residual CI Risks to Monitor on First Remote Run
- `ubuntu-latest` Playwright Chromium dependency installation (`npx playwright install chromium --with-deps`) and timing under shared CI CPU limits (currently configured with 1 worker for deterministic backend SQLite/Playwright sequencing).
- First execution of `python -m alembic upgrade head` + `test_live_postgresql_rls_non_superuser_isolation` on clean `postgres:16` container (including `downgrade 20261209_0003 -> upgrade head` under `DATABASE_URL` / `TEST_DATABASE_URL`).
