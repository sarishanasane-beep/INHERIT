# INHERIT Private Beta Rollout Plan

> [!IMPORTANT]
> **Honest Readiness Statement:** As of `2026-12-09`, INHERIT is **locally verified end-to-end** (SQLite + Mock AI + Local Storage + Playwright Chromium E2E) and architecturally prepared for PostgreSQL 16 + OIDC JWKS, **NOT yet commercial or internet-production ready**. Private beta onboarding MUST remain paused until every blocking external gate below passes against real staging infrastructure.

---

## 1. Mandatory Go / No-Go Gates Before Invite #1

| Gate | Requirement | Current Status |
| --- | --- | --- |
| **G1. Live PostgreSQL 16 RLS** | `backend-and-rls` passes on PostgreSQL 16 with `NOSUPERUSER NOBYPASSRLS` role verified non-skipped (`test_live_postgresql_rls_non_superuser_isolation`) | **Pending CI/Staging PG run** (only offline DDL verified locally) |
| **G2. Managed OIDC Auth** | Real Clerk / Auth0 / Supabase tenant configured (`AUTH_PROVIDER_MODE=oidc_jwks`, `INHERIT_ENV=staging`, `AUTH_JWKS_URL`, issuer, audience) and verified; `dev-login` confirmed HTTP 403/disabled | **Pending external OIDC tenant** |
| **G3. Object Storage & Malware Scanning** | Replace `S3ObjectStorageStub` with S3/R2 signed adapter + virus scan hook for uploads | **Pending S3 adapter** |
| **G4. Verified AI Provider** | Confirm commercial API agreement, ZDR/data-retention guarantees, and cost quotas before enabling non-mock AI provider | **Blocked on BharatCode commercial/API docs verification** |
| **G5. Backup & Restore Drill on PostgreSQL** | Execute `pg_dump` + `pg_restore` drill onto isolated staging PostgreSQL and confirm document checksums + RLS intact | **Documented; SQLite backup verified locally only** |

---

## 2. Staged RolloutCohort (3 Pilot Teams Max)

Once G1–G5 pass:
- **Cohort 0 (Days 1–7): Internal Founder & Advisor Dogfooding (1 organization, 1 project).** Focus on upload stability, notification hygiene, and handover draft ergonomics.
- **Cohort 1 (Days 8–21): 2–3 Friendly Engineering/Research Teams (<= 15 users total).** Enable strict daily org AI token limits, monitor 4xx/5xx error rates and latency p95, and collect weekly structured handover audits.

---

## 3. Telemetry, Support & Kill-Switch Criteria

- **Immediate Pause / Rollback Triggers:**
  - Any cross-tenant data visibility anomaly (`HTTP 200` on cross-org/project IDs or unexpected row count under RLS).
  - Unhandled `5xx` rate > 1% over any 15-minute window or worker queue deadlock.
  - Any uncaught token-leakage or `dev-login` exposure in staging/production.
- **Operator Actions:**
  - Revoke offending handover grants immediately via admin endpoint (`/handovers/{id}/grants/{gid}/revoke`).
  - Disable non-mock AI extraction globally (`AI_PROVIDER_MODE=mock` or worker pause) without interrupting deterministic project/task/handover read workflows.
