# INHERIT — CI Failure Analysis 03 (Run `48311571454` & Diagnostics Hardening)

**Previous Run Inspected:** `48311571454` (`7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0`)  
**URL:** https://github.com/sarishanasane-beep/INHERIT/actions/runs/48311571454

---

## 1. Honest Evidence Statement on Run #2 (`48311571454`)

`Original Run #2 root cause not conclusively established because its raw pytest traceback was unavailable.`

- **Confirmed Observed Facts:**
  - `frontend` (`148329815308`): **CI VERIFIED** (`completed` / `success`).
  - `backend-and-rls` (`148329815910`): Steps 1–7 **CI VERIFIED** (`ubuntu-24.04`, Python `3.12`, `postgres:16`, `alembic upgrade head`, `seed_dev_db.py` x2); Step 8 (`Run full pytest suite`) **FAILED** (`Process completed with exit code 1.`); Step 9 (`phase0_spike.py`) **SKIPPED**.
  - `playwright-e2e` (`148330363806`): **SKIPPED** due to upstream `backend-and-rls` failure.
  - Raw logs (`/actions/jobs/148329815910/logs`) returned `403`, and browser viewing required `Sign in to view logs` (`gh` CLI absent, `GH_TOKEN`/`GITHUB_TOKEN` unset).
- **Root-Cause Defect Discovered via Code Audit (Fixed in `d02c39d`, `e310c81`):**
  - `TransactionalAPIRoute` cleared transaction-local context before `db.commit()` flushed un-flushed ORM inserts/updates, which violates PostgreSQL `FORCE ROW LEVEL SECURITY` `WITH CHECK` under `NOBYPASSRLS`.

---

## 2. CI Diagnostics Hardening (`5416ab3`, Phase H)

Updated [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml):
1. Captures `python --version`, `alembic upgrade head`, and `alembic current` into `alembic-migrate.log` (`set -o pipefail`).
2. Captures PostgreSQL `SELECT version()` and sanitized role attributes (`SELECT current_user, rolsuper, rolbypassrls`) into `pg-diag.log` (never prints `TEST_DATABASE_URL` or passwords).
3. Preserves pytest exit code (`set -o pipefail`) while capturing `--tb=short`, summary (`-v -rs`), `backend-junit.xml`, and `backend-pytest.log`.
4. Uploads diagnostics to `backend-failure-diagnostics-${{ github.run_id }}-${{ github.run_attempt }}` (`if: failure()`, `if-no-files-found: ignore`, `retention-days: 7`) and `playwright-failure-artifacts-${{ github.run_id }}-${{ github.run_attempt }}`.
5. **Artifact Upload Verification Status:** **NOT VERIFIED** live until next remote CI run (`ci.yml` YAML syntax validated locally: `YAML_OK jobs= ['backend-and-rls', 'frontend', 'playwright-e2e']`).
6. Node.js 20 deprecation warnings (`actions/checkout@v4`, `actions/setup-python@v5`, `actions/setup-node@v4`, `actions/upload-artifact@v4`) remain non-blocking and separate.
