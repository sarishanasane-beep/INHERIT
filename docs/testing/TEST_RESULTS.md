# INHERIT — Test Results Log

## Full Verification Run (2026-12-09)
1. **Backend pytest (`.\.venv\Scripts\python.exe -m pytest -v`):**
   - `21 passed, 0 failed` in `18.15s`
   - Covers `test_phase0_validation.py` (16), `test_tenancy_and_migrations.py` (3), and `test_end_to_end_mvp_api.py` (2)
2. **Phase 0 deterministic runner (`.\.venv\Scripts\python.exe scripts/phase0_spike.py`):**
   - Exited `0` (`Phase 0 deterministic validation PASSED.`)
3. **Frontend Vitest (`npm test` inside `frontend/`):**
   - `1 test file passed, 3 passed, 0 failed` (`3.45s`)
4. **Frontend TypeScript & Vite production build (`npm run build` inside `frontend/`):**
   - Exited `0` (`tsc -b && vite build`, built in `4.71s`)
5. **Alembic migration round-trip (`alembic upgrade head -> downgrade base -> upgrade head`):**
   - Exited `0` on SQLite (`20261209_0001_initial_schema`, `20261209_0002_postgresql_rls`)
6. **PostgreSQL RLS live test:**
   - Not executed (no local PostgreSQL or Docker available on host).
