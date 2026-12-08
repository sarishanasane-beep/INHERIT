# INHERIT — Test Results Log

## Engineering Hardening Verification Run (2026-12-09)
- **Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v`):**
  - **Passed:** `30`
  - **Failed:** `0`
  - **Skipped:** `1` (`test_live_postgresql_rls_non_superuser_isolation` — `TEST_DATABASE_URL` not configured)
  - **Duration:** `29.91s`
- **Phase 0 Deterministic Spike (`.\.venv\Scripts\python.exe scripts/phase0_spike.py`):**
  - **Result:** Exit code `0` (`Phase 0 deterministic validation PASSED.`)
- **Alembic Migration Round-Trip (`0001 -> 0002 -> 0003 -> base -> head` on temporary SQLite):**
  - **Result:** Exit code `0`
- **Frontend Vitest (`npm test` inside `frontend/`):**
  - **Passed:** `4` (`1` test file)
  - **Failed:** `0`
  - **Duration:** `4.10s`
- **Frontend TypeScript & Vite Production Build (`npm run build` inside `frontend/`):**
  - **Result:** Exit code `0` (`tsc -b && vite build`, `4.69s`)
