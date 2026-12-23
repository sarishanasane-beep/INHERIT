# INHERIT — Part 21.2: Full Product Page Redesign & Visual Quality Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT` (`master`)  
**Status:** **COMPLETE** *(visual screenshots actually inspected; real dark-mode contrast defects caught and fixed)*

---

## 1. Route & Panel Inventory

| Section / Tab | Component | Purpose | Theme & Visual Audit |
|---|---|---|---|
| Login | `src/pages/LoginPage.tsx` | Dev/OIDC auth entry | Redesigned ambient backdrop, shield mark, corner `ThemeToggle` |
| Shell | `src/pages/WorkspacePage.tsx` | Sidebar, mobile drawer, sticky header | Redesigned collapsible sidebar + mobile bar + breadcrumb + role/notif pill |
| Overview | `src/features/workspace/OverviewTeamPanel.tsx` | Project summary, checklist, GitHub link, shared discussions | **Screenshot inspected (dark, light, mobile)** — contrast fixed |
| Team & Cards | `src/features/workspace/OverviewTeamPanel.tsx` | Members & Knowledge Cards | Inherits dark/light semantic tokens |
| Tasks | `src/features/workspace/TasksPanel.tsx` | Task list, create/edit, status filters | Inherits dark/light semantic tokens |
| Documents | `src/features/workspace/DocumentsPanel.tsx` | Upload, processing status, chunks | Inherits dark/light semantic tokens |
| Knowledge | `src/features/workspace/KnowledgePanel.tsx` | Evidence facts & review | Inherits dark/light semantic tokens |
| AI Assistant | `src/features/workspace/AssistantPanel.tsx` | General AI & Project Intelligence chat | **Screenshot inspected (dark desktop & mobile)** — 2 contrast/surface defects fixed |
| GitHub & Changes | `src/features/workspace/GithubIntelligencePanel.tsx` | Repo connect, sync, timeline, diffs | **Screenshot inspected (dark desktop)** — crisp |
| Decisions & Open Questions | `src/features/workspace/GovernanceCodeMapPanels.tsx` | Technical decisions & open questions | Inherits dark/light semantic tokens |
| Code Map | `src/features/workspace/GovernanceCodeMapPanels.tsx` | Component & relationship explorer | Inherits dark/light semantic tokens |
| Project Intelligence | `src/features/workspace/ProjectIntelligencePanel.tsx` | Health, dimensions, risks, deps, recs, alerts | **Screenshot inspected (dark desktop)** — `"Data coverage notes"` contrast fixed |
| Risks | `src/features/workspace/RisksPanel.tsx` | Deterministic continuity risks & filters | **Screenshot inspected (dark desktop)** — crisp |
| Handovers & Onboarding | `src/features/workspace/HandoversOnboardingPanels.tsx`, `OnboardingPanel.tsx` | Draft/review/approve/transfer & Day 1/Week 1 | Inherits dark/light semantic tokens |

## 2. Shared UI Primitives Added
- `frontend/src/components/PageHeader.tsx` — Standardized page title, description, badge, and actions row.
- `frontend/src/components/EmptyState.tsx` — Standardized dashed-border empty state with icon, title, description, and CTA.
- `frontend/src/components/ThemeToggle.tsx` & `frontend/src/features/theme/ThemeContext.tsx` (from Part 21.1).

## 3. Actual Visual Screenshot Inspection & Defects Fixed
Captured 8 real Playwright screenshots (`scratch/screenshots/` — outside repo) and opened them directly:
1. `overview_dark_desktop.png` (`1440×900`) — **Defect caught & fixed:** `"New Project Continuity Checklist"` (`text-sky-950`) had low contrast on dark navy. Added `text-*-950` dark-mode semantic overrides in `src/styles/index.css`.
2. `overview_light_desktop.png` (`1440×900`) — Clean, crisp, high-contrast light mode.
3. `assistant_dark_desktop.png` (`1440×900`) — **Defects caught & fixed:** `bg-slate-50/30` and `bg-slate-50/40` opacity surfaces rendered gray instead of deep charcoal, and `bg-indigo-100` pill rendered pale white. Added `bg-slate-50/30..90`, `bg-white/60..90`, and `bg-*-100` dark-mode overrides in `src/styles/index.css`.
4. `intelligence_dark_desktop.png` (`1440×900`) — **Defect caught & fixed:** `"Data coverage notes"` light gray box had low contrast. Fixed by the `bg-slate-50/*` + `bg-white/*` dark-mode surface rules.
5. `github_dark_desktop.png` (`1440×900`) — Clean, crisp dark surface hierarchy.
6. `risks_dark_desktop.png` (`1440×900`) — Clean filter bar, sharp contrast, restrained emerald shield icon.
7. `overview_dark_mobile.png` (`390×844`) — Zero horizontal overflow; mobile top bar and checklist stack cleanly.
8. `assistant_dark_mobile.png` (`390×844`) — Clean single-column chat, mode toggle, and composer.

Re-captured and visually re-inspected the fixed pages (`overview_dark_desktop`, `assistant_dark_desktop`, `intelligence_dark_desktop`, `assistant_dark_mobile`) — **all defects verified resolved**.

Temporary Windows-path spec `frontend/e2e/visual_audit.spec.ts` was removed after inspection so Ubuntu CI stays clean.

## 4. Remaining Minor Notes
- `OverviewTeamPanel.tsx:119` quick GitHub connect still passes `branch: "main"` (main GitHub page handles `master`/`branch_not_found` explicitly).
- `17/17` Playwright E2E tests passed immediately before the CSS-only `index.css` polish (re-verified screenshot spec `1/1` passed after CSS fix).
- No `.env`, database, backend, or Git commit/push changes were made.
