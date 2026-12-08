# INHERIT — Playwright End-to-End Test Quality Report

**Suite Location:** [frontend/e2e/](file:///D:/Projects/INHERIT/frontend/e2e)  
**Test Run Status:** **VERIFIED** (`11 passed (46.0s)` via `npx playwright test --reporter=list` in `frontend/`)

---

## 1. Refactoring Summary

The original monolithic single-file spec (`frontend/e2e/inherit.spec.ts`) coupled all workflows sequentially. It was replaced with three focused modules:
- [helpers.ts](file:///D:/Projects/INHERIT/frontend/e2e/helpers.ts): Isolated per-test identity, org/project seeding via live FastAPI endpoints (`apiLogin`, `apiCreateOrg`, `apiAddOrgMember`, `apiCreateProject`, `apiAddProjectMember`), `loginInBrowser`, `openProjectWorkspace`, and `uid`.
- [journeys.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/journeys.spec.ts): Six independent continuity journeys (**Journeys A–F**). Every journey creates fresh unique tenants/users and runs in isolation with zero ordering dependencies.
- [authorization.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/authorization.spec.ts): Five independent fail-closed security and privacy tests covering API responses (`401`/`403`/`404`) and UI guards.

**Suite Hygiene Check:**
- Zero arbitrary fixed sleeps (`waitForTimeout` is not used anywhere in the E2E suite); synchronization uses Playwright auto-retrying web assertions (`toBeVisible`, `toContainText`, `toHaveCount`) and explicit HTTP response expectations.
- Backend reload persistence: Journeys A–F call `await page.reload()` and assert mutations remain persisted from FastAPI/SQLite storage rather than ephemeral client memory.
- Negative assertions included alongside positive paths (invalid file upload rejection, unanswerable assistant abstention, cross-tenant `404`/`403`, private chat denial, revoked access denial).

---

## 2. Production Defects Exposed & Fixed During E2E Execution

Running all 11 independent suites consecutively surfaced two genuine defects that were fixed and re-verified:
1. **Per-IP Rate Limit Too Low for High-Frequency Automated E2E + Silent `429` Swallowing:**
   - Running 11 independent tests back-to-back within 60 seconds exceeded the shared `300 req/min` in-memory bucket in [main.py](file:///D:/Projects/INHERIT/backend/app/main.py#L63-L98), returning HTTP `429` on org discovery without warning logs.
   - **Fix:** Differentiated rate limits by `inherit_env` (`test=2000`, `development=300`, `staging/production=120`), logged `http_rate_limited` warnings with `request_id`, and ensured `request_id_ctx.set(None)` resets on `429` responses.
2. **Workspace Error Swallowing (`Create a Project Workspace` Empty-State False Positive):**
   - [WorkspacePage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/WorkspacePage.tsx) previously rendered the onboarding empty state whenever `projects.length === 0`, even if `GET /organizations` or `GET /projects` returned an API error (`429`/`500`).
   - **Fix:** Surfaced `(orgsQuery.error ?? projectsQuery.error)` in a dedicated `role="alert"` banner and gated `"Create a Project Workspace"` on `!projectsQuery.isLoading && !projectsQuery.isError`.

---

## 3. Exact Playwright Execution Inventory (`11 passed in 46.0s`)

Command: `npx playwright test --reporter=list` (Chromium desktop, 1 worker, isolated Playwright SQLite backend on `127.0.0.1:8111` + Vite dev server on `127.0.0.1:5179`).

| # | Spec File | Test Case | Duration | Result |
| --- | --- | --- | --- | --- |
| 1 | `authorization.spec.ts` | Unauthenticated requests fail closed across API and browser | `2.2s` | **PASSED** |
| 2 | `authorization.spec.ts` | Organization owner without project membership is denied project access (403) | `720ms` | **PASSED** |
| 3 | `authorization.spec.ts` | Cross-organization resource access returns 404/403 and isolates UI workspace | `2.8s` | **PASSED** |
| 4 | `authorization.spec.ts` | Private AI conversations remain hidden from other project members | `1.9s` | **PASSED** |
| 5 | `authorization.spec.ts` | Revoked handover grants immediately terminate onboarding and project access | `4.0s` | **PASSED** |
| 6 | `journeys.spec.ts` | Journey A: Organization and project creation with persistent settings update | `2.3s` | **PASSED** |
| 7 | `journeys.spec.ts` | Journey B: Team collaboration, member knowledge cards, tasks, dependencies & decisions | `3.7s` | **PASSED** |
| 8 | `journeys.spec.ts` | Journey C: Document upload, versioning, authorized download, invalid type rejection & deletion | `3.4s` | **PASSED** |
| 9 | `journeys.spec.ts` | Journey D: Knowledge extraction, evidence provenance inspection, filtering & correction acceptance | `3.2s` | **PASSED** |
| 10 | `journeys.spec.ts` | Journey E: AI assistant grounded citations, unanswerable abstention & sharing | `2.3s` | **PASSED** |
| 11 | `journeys.spec.ts` | Journey F: Handover lifecycle, versioning with dispositions, approval, onboarding & acknowledgement persistence | `4.7s` | **PASSED** |

**Unit & Component Test Companion:** Vitest (`npm test`) verified `5 passed` (`1.75s` test execution, `4.87s` total) in `src/App.test.tsx`. Production bundle (`npm run build`: `tsc -b && vite build`) built `1649` modules in `5.80s` (`dist/assets/index-Cw5Norri.js 349.19 kB`).
