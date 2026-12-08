# INHERIT — Product Completion Baseline (Phase 0)

**Verification Date:** 2026-12-09  
**Repository:** `D:\Projects\INHERIT`  
**Branch / HEAD:** `master` @ `42952ee`  
**Python Environment:** `Python 3.12.10` (`.venv`)  
**Node / npm Environment:** `Node v26.7.0`, `npm 11.19.0`

## Baseline Verification Results
- **Backend Pytest (`.\.venv\Scripts\python.exe -m pytest -v`):** `30 passed, 0 failed, 1 skipped` (`30.30s`; skipped: `test_live_postgresql_rls_non_superuser_isolation` because `TEST_DATABASE_URL` is unset).
- **Phase 0 Runner (`.\.venv\Scripts\python.exe scripts/phase0_spike.py`):** Exited `0` (`Phase 0 deterministic validation PASSED.`).
- **Frontend Vitest (`npm test`):** `4 passed, 0 failed` (`3.03s`).
- **Frontend Production Build (`npm run build`):** Exited `0` (`tsc -b && vite build`, `4.66s`).
- **CI Workflow (`.github/workflows/ci.yml`):** Defines `backend-and-rls` (with `postgres:16` service) and `frontend` jobs; needs ruff/eslint/Playwright/explicit `NOBYPASSRLS` checks added.

## Workflow Readiness Matrix (Pre-Completion Baseline)
- **Fully implemented (API + UI):** Org create/list, Project create/list/overview.
- **Partially implemented (API ready, UI incomplete or minor endpoint gap):**
  - Tasks (missing `GET /tasks/{id}/dependencies` and UI edit/priority/assignee/due_date/dependency controls).
  - Documents (missing `DELETE /documents/{id}` and UI document list/versions/download/delete).
  - Knowledge (missing evidence detail view, filter controls, correction review UI).
  - Assistant (missing private conversation history list & retry UI).
  - Decisions (missing `PATCH /decisions/{id}` and UI edit).
  - Open Questions (missing UI assignee/resolution editing).
  - Code Map (missing `PATCH /code-map/components/{id}` and UI relationship creation).
  - Team & Member Cards (backend exists; no Team / Member Card UI tab).
  - Handovers & Onboarding (missing UI task disposition editor, publish/grant, and incoming Onboarding page).
- **Blocked by External Infra:** Live PostgreSQL RLS (`TEST_DATABASE_URL`), Managed OIDC tenant, Live BharatCode commercial API, S3/ClamAV/Email.
