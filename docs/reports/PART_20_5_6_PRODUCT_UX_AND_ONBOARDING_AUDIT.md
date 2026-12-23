# INHERIT — Part 20.5.6: Product UX & Onboarding Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Evidence Basis:** Vitest (`18/18`), Playwright E2E (`17/17`, Journeys A–J), and frontend feature inspection (`frontend/src/features/workspace/`).

## Product Clarity Checklist

| User Question | Current UX Evidence | Status |
|---|---|---|
| What does INHERIT do? | Clear workspace framing, overview metric shortcuts (`tasks_total`, `tasks_active`, `tasks_blocked` navigate to Tasks) | **PASS** |
| What knowledge has it ingested? | `DocumentsPanel.tsx` displays processing status, chunk inspection, and job retry/cancel | **PASS** |
| What does the AI know vs. not know? | Explicit `General AI` vs. `Project Intelligence` mode distinction, expandable citations, claim breakdown, abstention badges | **PASS** |
| Why was a risk detected? | `RisksPanel.tsx` and `ProjectIntelligencePanel.tsx` show lifecycle, filtering, dependencies, and evidence-linked alerts | **PASS** |
| Which source supports a recommendation? | Expandable source provenance & span highlighting (`KnowledgePanel.tsx`, `AssistantPanel.tsx`) | **PASS** |
| What can a new team member access? | `OnboardingPanel.tsx` Day 1 / Week 1 scoped view; backend enforces `403` on full tasks & general assistant | **PASS** |
| What remains private? | Private general conversations locked from project retrieval; unauthorized grants denied (`403`) | **PASS** |

## Minor UX Polish Opportunities (Non-Blocking)
1. Code-split the `550.28 kB` frontend bundle to improve initial load on slow mobile connections.
2. Add a quick in-app banner noting when the server is running in `AI_PROVIDER_MODE=mock` vs. live provider mode (if not already prominent in all states).
3. Surface a concise link to `PART_20_4_5` qualifier guidance when reviewing `ai_generated_interpretation` claims.
