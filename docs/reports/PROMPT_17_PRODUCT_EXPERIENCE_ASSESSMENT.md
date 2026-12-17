# INHERIT — Prompt 17 Product Experience Assessment

- **Baseline Commit:** `913ab7502460dd5ce8b9bcaf41e2dc0944ae7133` (`master`)
- **Scope:** Frontend SPA (`frontend/src/`), Playwright E2E coverage (`frontend/e2e/`), and connected API workflows.

---

## 1. Existing Product Structure & Design System

- **Stack:** React 18, TypeScript, Vite, Tailwind CSS, TanStack React Query, React Router (`BrowserRouter`), Lucide icons, Zod validation.
- **Design System:** Clean slate/indigo/emerald/amber/rose palette (`bg-slate-50`, `bg-white`, `rounded-xl border border-slate-200`, `StatusBadge` component in `frontend/src/components/StatusBadge.tsx`).
- **Entry & Routing (`frontend/src/App.tsx`):**
  - `/auth/callback` → `OidcCallbackPage`
  - `*` → `WorkspacePage` when authenticated, `LoginPage` otherwise.
- **Workspace Modules (`frontend/src/pages/WorkspacePage.tsx`):**
  - 12 tabs: `overview`, `team`, `tasks`, `documents`, `knowledge`, `assistant`, `github`, `decisions`, `questions`, `code-map`, `handovers`, `onboarding`.

---

## 2. Existing User Journeys (Playwright Baseline)

- `frontend/e2e/authorization.spec.ts` (4 tests): unauthenticated fail-closed, org owner without project membership `403`, cross-org `404/403` isolation, private AI thread isolation, revoked handover grant termination.
- `frontend/e2e/journeys.spec.ts` (11 tests, Journeys A–J): org/project creation + settings (A), team + member cards + tasks + decisions (B), document upload/versioning/download/delete (C), knowledge extraction + provenance + correction (D), AI assistant citations + abstention + share (E), handover lifecycle + onboarding + ack (F), multi-format ingestion + chunk inspector + review (G), assistant citations + reload persistence + private 403 (H), public GitHub sync + link confirmation + Code Map + citation (I), complete member handover + incoming onboarding + Ask Previous Owner + expiry/revocation (J).

---

## 3. UX Issues Identified (With File References)

1. **First-Time & Multi-Org/Project Creation Friction (`frontend/src/pages/WorkspacePage.tsx`):**
   - Creating an organization or project is only surfaced when `activeOrgId === ""` or `activeProjectId === ""` (lines 330–401). Once one org/project exists, users have **no UI control** to create another organization or project.
   - Users must manually type URL slugs (`orgSlug`, `projSlug`) with no auto-slugification from the name.
   - No loading skeleton while `orgsQuery.isLoading` or `projectsQuery.isLoading` resolves.
   - When an `incoming_member` logs in, `activeTab` still defaults to `"overview"`, triggering an immediate `403` on `/overview` before showing the amber banner (lines 72, 405–417).
2. **Flat Navigation & Missing Workspace Hierarchy (`frontend/src/pages/WorkspacePage.tsx`, `OverviewTeamPanel.tsx`):**
   - All 12 tabs are rendered as an ungrouped flat list (`TABS`, lines 51–64), obscuring the natural continuity workflow (`Workspace`, `Knowledge & Code`, `Transitions`).
   - Top of `<main>` lacks a clear context header (current Organization, Project, user's project role, and quick actions).
   - `OverviewPanel` (`OverviewTeamPanel.tsx:191–200`) renders `overview.counts` as static unclickable boxes and duplicates a bare GitHub URL input (`lines 264–284`) without linking to `GitHub & Changes`, `Tasks`, `Documents`, `Handovers`, or `Open Questions`.
   - Sidebar notifications (`WorkspacePage.tsx:258–283`) show a truncated list with no unread count badge and no action to jump to the relevant tab.
3. **Raw JSON Blobs & Missing Confirmation Guards in Handover Review (`frontend/src/features/workspace/HandoversOnboardingPanels.tsx`):**
   - **High-severity usability issue:** The 14-Section Intelligence Explorer (`lines 480–540`) renders raw `JSON.stringify(...)` for Responsibilities, Next Actions, Decisions, Open Questions, GitHub & Code Areas, Relevant Docs, Dependencies & Risks, Knowledge Gaps, and Incoming Priorities/Clarifications.
   - Consequential governance actions (`Approve Without Departing Member`, `Confirm & Transfer Task Ownership`, `Publish & Grant Access`, `Revoke Grant`, `lines 681–838`) execute immediately on single click without an explicit confirmation step.
   - No visual lifecycle stepper (`Reconstruct Draft` → `Review` → `Approve (Immutable)` → `Transfer & Publish`) and no auto-selection of the active handover when opening `Handovers`.
   - Task disposition editing slices `.slice(0, 6)` (`line 552`) and hardcodes rationale `"Updated during handover draft revision."` (`line 162`) instead of preserving/editing per-task rationale.
4. **Incoming Member Onboarding Clarity (`frontend/src/features/workspace/OnboardingPanel.tsx`):**
   - Grant scope (`tasks`, `decisions`, `documents`, `github`, `assistant_qna`, `exclude_private_conversations`) is returned by the API (`data.access_grant.scope`) but not visibly summarized as clear authorization pills.
   - No loading skeleton during `handoversQuery.isLoading || onboardingQuery.isLoading`.

---

## 4. Prioritized Implementation Plan (Prompt 17)

1. **Workspace Shell & First-Time Journey (`WorkspacePage.tsx`):**
   - Add "+ New Organization" and "+ New Project" toggles in the sidebar so users can create orgs/projects anytime, plus auto-slugify from names (editable before submit).
   - Group the 12 navigation tabs under clear section headings (`Project Workspace`, `Knowledge & Code`, `Continuity & Handovers`), add a project header bar with active org/project/role badge, unread notification count badge + quick-jump button, loading skeletons, and auto-select `"onboarding"` for `incoming_member` users.
2. **Overview Continuity Hub (`OverviewTeamPanel.tsx`):**
   - Make overview metric tiles clickable to jump directly to `Tasks`, `Documents`, `Decisions`, `Open Questions`, and `Handovers`; add a concise "Needs Attention & Quick Actions" strip without removing any existing functionality.
3. **Human-Readable 14-Section Handover Explorer & Confirmation Guardrails (`HandoversOnboardingPanels.tsx`):**
   - Replace all `JSON.stringify(...)` blocks in the 14-section explorer with structured, readable cards/lists showing provenance badges, statuses, owners, and gaps.
   - Add a 4-stage lifecycle progress bar (`Draft / Generated` → `Under Review` → `Approved (Immutable)` → `Published & Granted`), auto-select the first handover if none is selected, remove the 6-task truncation (or show all with per-task rationale input), and add inline confirmation dialogs for `Approve Without Departing Member`, `Confirm & Transfer Task Ownership`, `Publish & Grant Access`, and `Revoke Grant`.
4. **Incoming Member Onboarding Polish (`OnboardingPanel.tsx`):**
   - Display explicit `Grant Scope` badges, clear separation between **Inherited Snapshot** and **Your Onboarding Actions**, and loading skeletons.
5. **Verification & Tests:**
   - Update/verify Vitest (`App.test.tsx`), TypeScript (`tsc --noEmit`), Vite production build (`npm run build`), Playwright E2E (`authorization.spec.ts` and `journeys.spec.ts`), and backend pytest.
