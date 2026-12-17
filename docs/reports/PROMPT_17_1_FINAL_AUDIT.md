# INHERIT — Prompt 17.1 Final Product Experience Audit

- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master`
- **Baseline Commit (`HEAD` & `origin/master`):** `913ab7502460dd5ce8b9bcaf41e2dc0944ae7133`
- **Audit Mode:** Read-only inspection (all changes left unstaged and uncommitted; `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` untouched)
- **Commit Readiness Verdict:** **`READY FOR COMMIT APPROVAL`** *(zero security or blocking functional regressions; 2 Low-severity UX polish findings documented below)*

---

## 1. Git Scope & Files Inspected

- **Modified Tracked Files (`6`):**
  1. `frontend/src/pages/WorkspacePage.tsx`
  2. `frontend/src/features/workspace/OverviewTeamPanel.tsx`
  3. `frontend/src/features/workspace/HandoversOnboardingPanels.tsx`
  4. `frontend/src/features/workspace/OnboardingPanel.tsx`
  5. `frontend/src/App.test.tsx`
  6. `frontend/e2e/authorization.spec.ts`
- **New Prompt 17 Reports (`2`):**
  1. `docs/reports/PROMPT_17_PRODUCT_EXPERIENCE_ASSESSMENT.md`
  2. `docs/reports/PROMPT_17_PRODUCT_EXPERIENCE_REPORT.md`
- **Audit Deliverable (`1`):**
  1. `docs/reports/PROMPT_17_1_FINAL_AUDIT.md`
- **Excluded Pre-Existing Untracked File:** `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` (untouched).
- **Git Diff Hygiene (`git diff --check`):** Exited `0` (`6 files changed, 816 insertions(+), 144 deletions(-)`). All changes belong strictly to Prompt 17.

---

## 2. Verification Checklist & Findings

### Security, Privacy & Immutability Verification (No Regressions)
- **Navigation & `incoming_member` Routing:** `WorkspacePage.tsx` auto-routes `incoming_member` to `"onboarding"` and keeps the amber scoped-role notice if another tab is clicked. Backend `require_project_member` and `assert_handover_scoped_access` remain unchanged and authoritative.
- **Onboarding Scope Parity (`OnboardingPanel.tsx` ↔ `handover_service.py` & `knowledge_handover_routes.py`):** `OnboardingPanel` displays the exact 6 scope flags normalized by `_normalize_grant_scope` (`handover_overview`, `tasks`, `decisions`, `documents`, `github`, `assistant_qna`) plus `private AI excluded` (`exclude_private_conversations: True`), matching backend enforcement in `get_incoming_onboarding_view` and `ask_handover_scoped_question`.
- **XSS / DOM Safety:** Static scan of `WorkspacePage.tsx`, `HandoversOnboardingPanels.tsx`, and `OnboardingPanel.tsx` confirmed zero occurrences of `dangerouslySetInnerHTML`, `innerHTML`, or `eval(`.
- **Handover Lifecycle & Grant Revocation Guardrails:** `HandoversOnboardingPanels.tsx` renders all 14 intelligence sections as structured UI (zero raw `JSON.stringify` display blocks remaining), exposes per-task rationale inputs without truncating tasks, preserves immutable version locks, and enforces a two-step `Revoke Grant` → `Confirm Revoke` / `Cancel` flow.
- **Test Quality:** `frontend/src/App.test.tsx` adds a full behavioral test asserting `incoming_member` auto-routing to Onboarding, `Granted Scope` badges, grouped navigation headings, and `+ New Org` auto-slugification; `frontend/e2e/authorization.spec.ts` asserts the new `Confirm Revoke` step followed by immediate `403/404` onboarding and API termination.

### Findings by Severity

- **Critical / High / Medium:** None (`0` findings).
- **Low 1 — Overview Task Metric Keys Mismatch (`frontend/src/features/workspace/OverviewTeamPanel.tsx:31-42, 236`):**
  - Backend `/overview` (`backend/app/api/v1/workspace_routes.py:179-186`) returns `counts` keys `tasks_total`, `tasks_active`, `tasks_blocked`, `decisions`, `open_questions`, and `documents`.
  - `COUNT_KEY_TO_TAB` maps `decisions`, `open_questions`, and `documents` accurately, but maps `tasks`, `open_tasks`, `blocked_tasks` instead of `tasks_total`, `tasks_active`, `tasks_blocked`, and the empty-project checklist checks `overview.counts.tasks ?? 0`. As a result, `decisions`, `open_questions`, and `documents` tiles are clickable shortcuts, while the 3 task tiles render as non-clickable cards.
- **Low 2 — `incoming_member` Fires Background `/overview` Query (`frontend/src/pages/WorkspacePage.tsx:145-153`):**
  - `overviewQuery` uses `enabled: Boolean(baseProjectPath)` without `&& !isIncomingOnly`. Even when `incoming_member` auto-routes to `"onboarding"`, the client fires `/overview` (returning `403`, which `journeys.spec.ts` Journey J also observes). No data leaks and no UI error banner blocks onboarding.

---

## 3. Existing Verification Evidence & Outstanding CI Requirements

- **Observed Local Results (from Prompt 17 after final code edits):**
  - Frontend Vitest (`npm test`): **`13 passed (13)`** (`oidc.test.ts`: `2`, `App.test.tsx`: `11`)
  - TypeScript (`npx tsc --noEmit`): exited **`0`**
  - Production build (`npm run build`): **`1653 modules transformed`**, exited **`0`**
  - Playwright E2E (`npx playwright test --reporter=list`): **`15 passed`** (`authorization.spec.ts`: `4`, `journeys.spec.ts` Journeys A–J: `11`)
  - Backend Pytest: **`70 passed, 1 skipped`** (`test_live_postgresql_rls_non_superuser_isolation` skipped locally because `TEST_DATABASE_URL` is unset on Windows)
## 4. Prompt 17.2 Resolution of Both Low Findings

Both Low-severity findings above were resolved cleanly without backend changes:

1. **Overview Task Metric Shortcuts (`frontend/src/features/workspace/OverviewTeamPanel.tsx`):**
   - Added `tasks_total`, `tasks_active`, and `tasks_blocked` to `COUNT_KEY_TO_TAB` (`-> "tasks"`) and updated the empty-project continuity checklist to check `overview.counts.tasks_total ?? overview.counts.tasks ?? 0`.
2. **Avoided Unnecessary `/overview` Fetch for `incoming_member` (`frontend/src/pages/WorkspacePage.tsx`):**
   - Computed `isIncomingOnly` before `overviewQuery` and gated `overviewQuery` with `enabled: Boolean(baseProjectPath) && !isIncomingOnly`.
3. **Updated Verification Results (Post-17.2):**
   - **Frontend Vitest (`npm test`):** **`14 passed (14)`** across **`2` files** (`oidc.test.ts`: `2`, `App.test.tsx`: `12`), including new assertions verifying `tasks_total`/`tasks_active`/`tasks_blocked` navigation and `overviewRequested === false` for `incoming_member`.
   - **TypeScript (`npx tsc --noEmit`) & Production Build (`npm run build`):** Exited **`0`** (`1653 modules transformed`, `4.70s`).
   - **Playwright E2E (`npx playwright test --reporter=list`):** **`15 passed (1.1m)`**, `PW_EXIT=0`.
