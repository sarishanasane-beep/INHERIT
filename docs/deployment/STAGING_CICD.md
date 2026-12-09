# INHERIT — Staging CI/CD & Manual Release Gate Guide

## 1. Continuous Verification Workflow ([ci.yml](file:///D:/Projects/INHERIT/.github/workflows/ci.yml))

Every push and PR to `master` executes:
1. **`backend-and-rls`:** PostgreSQL 16 + dedicated `inherit_app_rls_test` (`NOSUPERUSER NOBYPASSRLS`) + Alembic `upgrade head` + idempotent seed + full `pytest` with `INHERIT_REQUIRE_PG_RLS=1` + Phase 0 spike + local recovery drill verification.
2. **`frontend`:** `npm ci` + Vitest suite + TypeScript & Vite production build.
3. **`playwright-e2e`:** Full browser E2E suite against live FastAPI + built SPA bundle.

---

## 2. Gated Staging Deployment Workflow ([staging-deploy.yml](file:///D:/Projects/INHERIT/.github/workflows/staging-deploy.yml))

- **Trigger:** Strictly **`workflow_dispatch`** (never auto-deploys on branch push).
- **Stage 1 (`verify-release-candidate`):** Confirms target is `staging` and verifies clean container builds (`Dockerfile.backend` and `frontend/Dockerfile`) tagged by Git SHA.
- **Stage 2 (`staging-deploy`):** Guarded by protected GitHub Environment **`staging`**:
  1. Fails safely unless `vars.STAGING_DEPLOY_ENABLED == "true"` and `vars.STAGING_API_URL` is configured.
  2. Executes `alembic -c alembic.ini upgrade head` using `secrets.STAGING_MIGRATION_DATABASE_URL` (`inherit_migrator`).
  3. Verifies live health/DB readiness via `GET /api/v1/ready` after rollout.

---

## 3. Activation Procedure (User-Controlled)

1. In GitHub Repository Settings -> **Environments**, create environment **`staging`** with **Required reviewers** enabled.
2. Add hosting rollout commands/registry push credentials only under `staging` environment secrets, configure `STAGING_MIGRATION_DATABASE_URL` and `STAGING_API_URL`, then set `STAGING_DEPLOY_ENABLED=true`.
3. Trigger **Actions -> Staging Release Pipeline (Manual Gate) -> Run workflow** after verifying `CI` passes for the target commit SHA.
