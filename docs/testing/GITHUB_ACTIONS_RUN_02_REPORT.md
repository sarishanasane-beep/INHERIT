# INHERIT — GitHub Actions Run #2 Report

**Workflow:** [ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml) (`INHERIT CI`)  
**Trigger Commit:** `7fc7e301c63d3e79d5f5a9ff7237e55a6dfc8bf0` (`fix(ci): use stable Ubuntu runner and Python 3.12 selector`)  
**Run ID / Number:** `48311571454` (Run `#2`)  
**Run URL:** https://github.com/sarishanasane-beep/INHERIT/actions/runs/48311571454  
**Overall Run Status:** `completed` — **`failure`** (`PARTIALLY VERIFIED`)

---

## 1. Job-by-Job Outcome

| Job | Job ID | Runner | Status | Conclusion | Upstream Dependencies |
| --- | --- | --- | --- | --- | --- |
| `backend-and-rls` | `148329815910` | `ubuntu-24.04` + `postgres:16` | `completed` | **`failure`** | None |
| `frontend` | `148329815308` | `ubuntu-latest` | `completed` | **`success`** | None |
| `playwright-e2e` | `148330363806` | `ubuntu-24.04` | `completed` | **`skipped`** | `needs: [backend-and-rls, frontend]` |

---

## 2. Step-by-Step Telemetry Observed via GitHub API & Web Check

### 2.1 `backend-and-rls` (`148329815910`)
1. `Set up job` -> `completed` / **`success`**
2. `Initialize containers` (`postgres:16` + `pg_isready -U postgres -d inherit_test`) -> `completed` / **`success`**
3. `Run actions/checkout@v4` -> `completed` / **`success`**
4. `Run actions/setup-python@v5` (`python-version: "3.12"` on `ubuntu-24.04`) -> `completed` / **`success`**
5. `Run python -m pip install -r requirements.txt` -> `completed` / **`success`**
6. `Run Alembic migrations on PostgreSQL 16` (`python -m alembic upgrade head`) -> `completed` / **`success`**
7. `Verify idempotent seed against PostgreSQL 16` (`python scripts/seed_dev_db.py` x2) -> `completed` / **`success`**
8. `Run full pytest suite (fails if live PostgreSQL RLS test is skipped)` (`python -m pytest -v -rs backend/tests`) -> `completed` / **`failure`** (`Process completed with exit code 1.`)
9. `Run Phase 0 deterministic validation spike` -> `completed` / **`skipped`**

### 2.2 `frontend` (`148329815308`)
1. `Set up job` -> **`success`**
2. `Run actions/checkout@v4` -> **`success`**
3. `Run actions/setup-node@v4` (`node-version: "22"`) -> **`success`**
4. `Run npm ci` -> **`success`**
5. `Run npm test` -> **`success`**
6. `Run npm run build` -> **`success`**

### 2.3 `playwright-e2e` (`148330363806`)
- `completed` / **`skipped`** because `backend-and-rls` failed. Browser E2E was **NOT** executed on GitHub Actions in Run `#2` (verified locally only: `11 passed`).

---

## 3. Annotations & Log Access Visibility
- **Failure Annotation (`/check-runs/148329815910/annotations`):**
  `Process completed with exit code 1.` (Step 8).
- **Deprecation Warning Annotation:**
  `Node.js 20 is deprecated. The following actions target Node.js 20 but are being forced to run on Node.js 24: actions/checkout@v4, actions/setup-python@v5.`
- **Raw Log Visibility Boundary:** Unauthenticated REST calls to `/actions/jobs/148329815910/logs` return `403` (`Must have admin rights to Repository`), and GitHub Actions UI requires browser sign-in (`Sign in to view logs`). Therefore, per-test stdout from inside Step 8 on Run `#2` could not be downloaded directly without repository sign-in.
