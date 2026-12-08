# INHERIT — Autonomous Engineering Report 05
## External Release Gate Preparation & Controlled Staging Readiness

---

## 1. What Was Inspected

- **Git & Hygiene State (`D:\Projects\INHERIT`):**
  - Branch: `master` at commit `a24962a`; no upstream remote configured (`git remote -v` empty); `.env.example` is the only `.env*` file tracked in Git (`git ls-files`); `.gitignore` excludes `.env`, `.env.*` (except `!.env.example`), `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*credentials*.json`, `*secret*.json`, `secrets/`, `*.db`, `local_storage/`, `.e2e_tmp/`, and build/report artifacts.
  - Host toolchain check: `psql=False`, `docker=False`, `gh=False`.
- **Specification & Previous Gate Reports:**
  - Read [RELEASE_READINESS_ASSESSMENT.md](file:///D:/Projects/INHERIT/docs/RELEASE_READINESS_ASSESSMENT.md), [AUTONOMOUS_ENGINEERING_REPORT_04.md](file:///D:/Projects/INHERIT/docs/AUTONOMOUS_ENGINEERING_REPORT_04.md), [POSTGRESQL_RLS_VERIFICATION.md](file:///D:/Projects/INHERIT/docs/testing/POSTGRESQL_RLS_VERIFICATION.md), [CI_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/CI_VERIFICATION_REPORT.md), [SECURITY_RELEASE_REVIEW.md](file:///D:/Projects/INHERIT/docs/testing/SECURITY_RELEASE_REVIEW.md), [RECOVERY_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/RECOVERY_VERIFICATION_REPORT.md), [PRIVATE_BETA_PLAN.md](file:///D:/Projects/INHERIT/docs/PRIVATE_BETA_PLAN.md), and [BACKUP_AND_RECOVERY.md](file:///D:/Projects/INHERIT/docs/BACKUP_AND_RECOVERY.md).
- **Runtime Config, Storage, OIDC, AI & Worker Modules:**
  - Inspected [config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py), [main.py](file:///D:/Projects/INHERIT/backend/app/main.py), [core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py), [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py), [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), [uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py), [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py), [factory.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/factory.py), [base.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/base.py), [bharatcode_dev.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/bharatcode_dev.py), [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py), [AssistantPanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/AssistantPanel.tsx), and [KnowledgePanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/KnowledgePanel.tsx).

---

## 2. What Was Changed

### Code & Test Hardening (Fail-Closed Fallbacks + AI Transparency)
- [factory.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/factory.py) & [config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py) & [.env.example](file:///D:/Projects/INHERIT/.env.example): Refused silent `MockAIProvider` fallback in `production` (unconditionally forbidden) and in `staging` unless `ALLOW_STAGING_MOCK_AI=true` is explicitly configured for non-AI staging tests.
- [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py): Refused `STORAGE_BACKEND=local` inside `build_object_storage` when `INHERIT_ENV` is `staging` or `production`.
- [main.py](file:///D:/Projects/INHERIT/backend/app/main.py): Validated `build_object_storage(cfg)`, `build_ai_provider(cfg)`, and non-SQLite `database_url` during `create_app` startup for `staging`/`production` (alongside existing `build_auth_provider(cfg)` enforcement).
- [core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py): Stopped `/ready` from reporting `"mock_ready"` in staging/production unless explicitly opted in via `ALLOW_STAGING_MOCK_AI=true`.
- [test_security_hardening.py](file:///D:/Projects/INHERIT/backend/tests/test_security_hardening.py): Added `test_staging_and_production_reject_silent_local_storage_sqlite_and_mock_ai`.
- [AssistantPanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/AssistantPanel.tsx) & [KnowledgePanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/KnowledgePanel.tsx): Added explicit UI disclosures alerting users when prompts or source excerpts may be processed by a configured external AI provider.

### Deployment & Gate Documentation Created
1. [STAGING_ARCHITECTURE.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_ARCHITECTURE.md)
2. [ENVIRONMENT_CONFIGURATION.md](file:///D:/Projects/INHERIT/docs/deployment/ENVIRONMENT_CONFIGURATION.md)
3. [OIDC_INTEGRATION_GUIDE.md](file:///D:/Projects/INHERIT/docs/deployment/OIDC_INTEGRATION_GUIDE.md)
4. [STORAGE_AND_MALWARE_SCANNING.md](file:///D:/Projects/INHERIT/docs/deployment/STORAGE_AND_MALWARE_SCANNING.md)
5. [AI_PROVIDER_DUE_DILIGENCE.md](file:///D:/Projects/INHERIT/docs/deployment/AI_PROVIDER_DUE_DILIGENCE.md)
6. [STAGING_RECOVERY_DRILL.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_RECOVERY_DRILL.md)
7. [RELEASE_GATE_TRACKER.md](file:///D:/Projects/INHERIT/docs/RELEASE_GATE_TRACKER.md)
8. `docs/AUTONOMOUS_ENGINEERING_REPORT_05.md` (this report)

---

## 3. Which Tests Passed (Post-Edit Local Run)

| Verification Command | Result | Scope / Caveat |
| --- | --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -v -rs` | `33 passed, 1 skipped, 1 warning in 27.99s` (`PYTEST_EXIT=0`) | `test_live_postgresql_rls_non_superuser_isolation` skipped solely because `TEST_DATABASE_URL` is unset |
| `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | `Phase 0 deterministic validation PASSED.` (`SPIKE_EXIT=0`) | Deterministic Phase 0 claims/contradiction/handover spike |
| `npm test` (in `frontend/`) | `1` file, `5 passed` (`5.21s`, `VITEST_EXIT=0`) | Vitest React component & error-state tests |
| `npm run build` (in `frontend/`) | `1649` modules built in `4.71s` (`dist/assets/index-C6rZ8c4v.js 349.71 kB`, `BUILD_EXIT=0`) | TypeScript check (`tsc -b`) + Vite bundle |
| `npx playwright test --reporter=list` (in `frontend/`) | `11 passed (48.7s)` (`PW_EXIT=0`) | Journeys A–F + 5 AuthZ/isolation specs against live local FastAPI + Vite dev stack |

---

## 4. Which External Gates Remain Blocked / Unverified

Full tracker: [RELEASE_GATE_TRACKER.md](file:///D:/Projects/INHERIT/docs/RELEASE_GATE_TRACKER.md)

| Gate | Status | Reason Blocked / Unverified Locally |
| --- | --- | --- |
| **G1. Real PostgreSQL 16 RLS (`NOSUPERUSER NOBYPASSRLS`)** | **PARTIALLY VERIFIED** *(live PG **BLOCKED**)* | No `psql` or `docker` binary on host; `TEST_DATABASE_URL` unset |
| **G2. GitHub Actions CI Execution** | **PARTIALLY VERIFIED** *(remote CI **NOT VERIFIED**)* | No GitHub remote configured; branch remains local & unpushed by policy |
| **G3. Staging PostgreSQL + Object Storage Recovery Drill** | **PARTIALLY VERIFIED** *(PG/S3 **BLOCKED**)* | No provisioned staging PostgreSQL 16 DB or S3/R2 bucket exists |
| **G4. Live Managed OIDC Authentication** | **PARTIALLY VERIFIED** *(live IdP **NOT VERIFIED**)* | No external IdP tenant (`AUTH_JWKS_URL`) or SPA PKCE redirect wiring configured yet |
| **G5. Malware Scanning + AI Commercial/DPA Terms** | **NOT VERIFIED** | `S3ObjectStorageStub` + `DevNoOpMalwareScanner` active locally; BharatCode official API/DPA/ZDR unverified |

---

## 5. Safe Push Checklist & User Approvals Required

### Local Branch Safe-Push Checklist
- **Branch & History:** Local `master` containing clean verified commits (`f6e4da5`, `57e23c5`, `42952ee`, `ff305d2`, `a24962a`, plus Prompt 05 commit).
- **Remote & Tracking:** No remote (`origin`) is configured (`git remote -v` empty), so `master` is neither pushed nor tracking any upstream branch.
- **What Will Be Pushed (Only Upon Explicit User Approval):** Entire `master` branch (`backend/`, `frontend/`, `worker/`, `scripts/`, `docs/`, `.github/workflows/ci.yml`, `.env.example`, `.gitignore`). No `.env` or secret material is tracked.
- **User-Controlled Steps to Execute G1 + G2 Remotely:**
  1. Inspect `git log --stat -n 3` locally.
  2. Configure an authorized private GitHub repository (`git remote add origin <repo-url>`).
  3. Explicitly approve & run `git push -u origin master`.
  4. Monitor GitHub Actions (`backend-and-rls`, `frontend`, `playwright-e2e`) and confirm `test_live_postgresql_rls_non_superuser_isolation` passes with `0` skipped tests under `INHERIT_REQUIRE_PG_RLS="1"`.

*(Optional Local G1 Alternative if Docker Desktop is installed later by user)*: Start disposable PostgreSQL 16 (`POSTGRES_DB=inherit_test`), create/use `TEST_DATABASE_URL`, and execute `INHERIT_REQUIRE_PG_RLS=1 .\.venv\Scripts\python.exe -m pytest -v -rs backend/tests/test_postgresql_rls.py`.

### Approvals Required From User Before Infrastructure Progress
1. **GitHub Remote & Push Approval:** Authorizing `origin` creation and pushing `master` to trigger CI Gate G2/G1.
2. **Cloud Account & Spend Approval:** Confirming provider pricing and authorizing staging PostgreSQL 16, private S3/R2 bucket, hosting services, and private `clamd` compute.
3. **Managed OIDC Tenant Registration:** Creating a staging OIDC app (`AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`) + authorizing SPA PKCE wiring.
4. **AI Vendor Contract/DPA Signoff:** Reviewing BharatCode (or alternative provider) API terms, ZDR policy, non-training clause, and token budget before enabling live external inference.

---

## 6. Explicit Engineering Decisions (Required Questions)

1. **Is a push safe to consider?** **Yes — after user review and remote creation.** Git history is clean, secrets are excluded, `.gitignore` is intact, and all local suites pass. Do not push automatically without user approval.
2. **Can staging provisioning begin?** **Blueprints and runtime guardrails are ready, but provisioning itself is NOT authorized until the user approves provider choice, budget, OIDC tenant setup, and S3/ClamAV adapters.**
3. **Is private beta approved?** **NO — NOT APPROVED.** Private beta onboarding remains blocked until Gates **G1–G5** achieve verified execution evidence.
