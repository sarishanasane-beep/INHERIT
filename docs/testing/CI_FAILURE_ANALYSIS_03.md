# INHERIT — CI Failure Analysis 03 (Run `48311571454` Investigation & Diagnostics Hardening)

**Run Inspected:** `48311571454` (Commit `7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0`)  
**URL:** https://github.com/sarishanasane-beep/INHERIT/actions/runs/48311571454  
**Log Visibility:** Raw Step 8 stdout remains **BLOCKED** for unauthenticated callers (`403` REST API / `Sign in to view logs` in browser; `gh` CLI not installed; `GH_TOKEN`/`GITHUB_TOKEN` unset).

---

## 1. Confirmed Observed Evidence vs. Local Reproduction

| Fact | Source | Status |
| --- | --- | --- |
| `frontend` job (`148329815308`) passed (`npm ci`, `npm test`, `npm run build`) | GitHub REST API `/jobs` | **VERIFIED** |
| `backend-and-rls` Steps 1–7 passed (`ubuntu-24.04`, Python `3.12`, `postgres:16`, `alembic upgrade head`, `seed_dev_db.py` x2) | GitHub REST API `/jobs` | **VERIFIED** |
| `backend-and-rls` Step 8 (`Run full pytest suite`) failed (`Process completed with exit code 1.`) | GitHub `/annotations` (`200`) | **VERIFIED** (exit status only) |
| Exact failing pytest traceback from Run `48311571454` Step 8 | `/actions/jobs/148329815910/logs` (`403`) & GitHub UI (`Sign in to view logs`) | **BLOCKED / NOT RETRIEVABLE** without GitHub auth |
| `TransactionalAPIRoute` cleared `app.current_organization_id` & `app.current_user_id` **before** `db.commit()` flushed pending ORM writes | Code audit of `deps.py` + `before_flush` regression tests (`d02c39d`, `e310c81`) | **VERIFIED** (root-cause bug reproduced & fixed locally) |

---

## 2. CI Diagnostics Hardening Applied (`e310c81`)

Updated [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml) without changing runner/Python compatibility, PostgreSQL 16, `INHERIT_REQUIRE_PG_RLS: "1"`, or job dependencies:
1. Updated Step 8 to preserve exit status (`set -o pipefail`) while outputting `--tb=short` and writing `backend-junit.xml` + `backend-pytest.log`.
2. Added `Upload backend failure diagnostics` (`if: failure()`, `actions/upload-artifact@v4`, `retention-days: 7`) so any future CI failure retains machine-readable JUnit XML + full traceback artifacts cleanly.
3. Validated updated workflow YAML locally (`YAML_OK jobs= ['backend-and-rls', 'frontend', 'playwright-e2e']`).

**Note on Node.js 20 Deprecation Warnings:** Still present on `actions/checkout@v4`, `actions/setup-python@v5`, `actions/setup-node@v4`, and `actions/upload-artifact@v4`; non-blocking and deferred to a separate maintenance PR per policy.
