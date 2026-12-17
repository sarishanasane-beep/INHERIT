# INHERIT — Master Implementation Prompt 16 Report
## Complete Handover, Member Knowledge Cards & Incoming-Member Onboarding

- **Milestone:** Prompt 16 — Complete Handover, Member Knowledge Cards & Incoming-Member Onboarding
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master`
- **Baseline Commit:** `4e0e3fbb12bc787fefd30e1154e648ba3003cc05`
- **Git Write Status:** Local uncommitted changes only (no commit, push, merge, deployment, provisioning, or external API activation; pre-existing untracked `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` preserved untouched)
- **Overall Verification Verdict:** **CONDITIONAL PASS** — All local deterministic backend, frontend, migration parity/roundtrip, security inspection, 25-case benchmark, and 15-test Playwright E2E checks passed; real PostgreSQL 16 `NOBYPASSRLS` CI execution and live BharatCode inference remain external release gates.

---

## 1. Initial Implementation Audit & Gap Analysis

### 1.1 Existing Functionality Reused (No Duplicate Tables/Services Created)
- ORM models in `backend/app/models/handover.py` (`Handover`, `HandoverVersion`, `HandoverItem`, `HandoverApproval`, `HandoverAccessGrant`, `HandoverAcknowledgement`), `backend/app/models/knowledge.py` (`MemberKnowledgeCard`), and `backend/app/models/operations.py` (`Notification`, `BackgroundJob`, `AuditLog`).
- PostgreSQL Row-Level Security (`ENABLE` + `FORCE ROW LEVEL SECURITY`) policies on all tenant-owned tables established cleanly in migrations `20261209_0001` through `20261211_0008`.
- Assistant orchestration, retrieval gating (`_is_source_retrieval_allowed`, `private_ai` exclusion), citation provenance, and idempotency in `backend/app/ai/assistant/` and `backend/app/ai/retrieval/keyword_search.py`.
- Workspace tabs and panels in `WorkspacePage.tsx`, `OverviewTeamPanel.tsx`, and `HandoversOnboardingPanels.tsx`.

### 1.2 Gaps Identified & Addressed
1. **Member Knowledge Cards:** Existing cards only aggregated owned `CodeComponent`, authored `TechnicalDecision`, and open `Task` titles. Added `completed_work`, `overdue` flags, `TaskDependency` links, `OpenQuestion`s, clean `Document`s, shared `Conversation`s (strictly excluding `private_ai`), GitHub commits/PRs (explicitly labeled inferred activity vs confirmed ownership), `CodeRelationship`s, approved handover history, claim origin classifications (`verified_source_fact`, `ai_generated_interpretation`, `inferred_responsibility`, `unknown`), deterministic Knowledge Coverage without productivity scoring, human dispute notes (`POST /member-cards/{user_id}/dispute`), and direct `"Initiate Handover"` navigation.
2. **Handover Initiation & 14-Section Intelligence Engine:** Extended `Handover` initiation with `handover_reason`, `expected_transition_date`, optional `incoming_user_id`, optional `reviewer_user_id`, `relevant_responsibilities`, `initiator_notes`, and optional worker-deferred generation (`defer_generation`). Built `compile_handover_intelligence_pack` generating all 14 Prompt 16 sections with source provenance, uncertainty/abstention flags, and legacy snapshot compatibility.
3. **Task Disposition & Explicit Ownership Transfer:** Added `proposed_owner_user_id`, `ownership_confirmed`, `ownership_transferred_at`, and `required_next_action` on `HandoverItem`, plus human-confirmed `POST /handovers/{handover_id}/transfer-ownership` writing `TaskHistory` and `AuditLog` entries without ever auto-reassigning tasks on generation.
4. **Review, Correction & Approval Lifecycle:** Added `POST /handovers/{id}/submit-review` (`under_review`), `POST /handovers/{id}/request-changes` (`changes_requested` with mandatory notes), `POST /handovers/{id}/regenerate`, flagged claim / clarification capture on new versions, and explicit UI disclosures whenever `approved_without_departing_member` is used.
5. **Incoming Member Onboarding & Scoped "Ask the Previous Owner":** Built personalized `day_1_plan` and `week_1_plan` planners (with zero fabricated deadlines and zero assumed task acceptance), non-mutating admin plan adjustments (`PATCH /handovers/{id}/onboarding`), `incoming_member` active-grant enforcement (`assert_handover_scoped_access` and expiry/revocation filtering across `list_handovers` and `versions`), handover-scoped `POST /handovers/{id}/ask` + `GET .../citations/{record_id}` with speaker disclosure, and `POST /handovers/{id}/questions` for escalating unrecorded items to `OpenQuestion`.
6. **Notifications & Worker Jobs:** Added partial unique `idempotency_key` index (`uq_notifications_org_recipient_idem`) in `Notification` and `create_notification(..., idempotency_key=...)`, emitting idempotent notifications for initiation, draft generation, review request, changes requested, approval, incoming assignment, publication/onboarding availability, grant expiry, and supersession, alongside `generate_handover_pack` and `check_expiring_handover_grants` handlers in `worker/runner.py`.

---

## 2. Files Changed & Database Migration

- **New Migration (`20261214_0009_handover_onboarding_intelligence.py`, `down_revision = "20261211_0008"`):** Additive columns on existing RLS-protected tables (`handovers`, `handover_versions`, `handover_items`, `handover_access_grants`, `member_knowledge_cards`, `notifications`) plus partial unique index `uq_notifications_org_recipient_idem`.
- **New Source, Test & Doc Files (`6` untracked Prompt 16 files):**
  - `backend/app/services/handover_intelligence.py`
  - `backend/migrations/versions/20261214_0009_handover_onboarding_intelligence.py`
  - `backend/tests/test_prompt16_handover_onboarding.py`
  - `frontend/src/features/workspace/OnboardingPanel.tsx`
  - `docs/ai/HANDOVER_ONBOARDING_EVALUATION.md`
  - `docs/reports/PROMPT_16_HANDOVER_ONBOARDING_IMPLEMENTATION.md`
- **Modified Tracked Files (`26` files):**
  - Backend: `backend/app/models/{handover,knowledge,operations}.py`, `backend/app/schemas/api.py`, `backend/app/services/{audit,handover_service}.py`, `backend/app/api/v1/knowledge_handover_routes.py`, `backend/app/ai/assistant/{evidence_pack,orchestrator}.py`, `backend/app/ai/retrieval/keyword_search.py`, `backend/app/ai/evaluation.py`, `worker/runner.py`
  - Frontend: `frontend/src/types/api.ts`, `frontend/src/components/StatusBadge.tsx`, `frontend/src/pages/WorkspacePage.tsx`, `frontend/src/features/workspace/{OverviewTeamPanel,HandoversOnboardingPanels}.tsx`, `frontend/src/App.test.tsx`, `frontend/e2e/journeys.spec.ts`
  - Docs: `README.md`, `docs/adr/ADR-005-immutable-handover-versions-and-dispositions.md`, `docs/ai/KNOWLEDGE_ENGINE_EVALUATION.md`, `docs/architecture/{API_CONVENTIONS,DATABASE_DESIGN,SECURITY_MODEL,SYSTEM_ARCHITECTURE}.md`

---

## 3. API, Frontend & Security Decisions

### 3.1 API Summary
- `GET /member-cards/{target_user_id}` and `POST /member-cards/{target_user_id}/dispute`
- `POST /handovers`, `POST /handovers/{id}/regenerate`, `POST /handovers/{id}/submit-review`, `POST /handovers/{id}/request-changes`, `POST /handovers/{id}/transfer-ownership`
- `GET /handovers/{id}/onboarding`, `PATCH /handovers/{id}/onboarding`
- `POST /handovers/{id}/ask`, `GET /handovers/{id}/conversations/{cid}/citations/{rid}`, `POST /handovers/{id}/questions`

### 3.2 Security & Privacy Decisions
1. **Strict Scoped Grant Fail-Closed:** `incoming_member` access is blocked across `GET /handovers`, `/versions`, `/onboarding`, `/ask`, `/citations/{rid}`, and `/questions` unless the handover has a `published` version matched by an unrevoked, unexpired `HandoverAccessGrant`.
2. **Private Conversation & Document Gating:** `private_ai` chats from any member are strictly excluded from Member Cards, Handover Intelligence packs (`Conversation.visibility == "project_shared"`), and handover Q&A retrieval (`include_private_user_ai=False`). Quarantined/deleted/superseded docs remain blocked via `_is_source_retrieval_allowed`.
3. **Human Control Over Task Ownership & Approval:** Handover generation never modifies `Task.assignee_user_id`; task transfers require `PROJECT_ADMIN_ROLES`, an approved/published handover, and explicit `confirm_reassignment=true`.
4. **Static Frontend XSS Safety:** Verified `OnboardingPanel.tsx`, `HandoversOnboardingPanels.tsx`, and `OverviewTeamPanel.tsx` contain zero occurrences of `dangerouslySetInnerHTML`, `innerHTML`, or `eval(`.

---

## 4. Verification Results (Observed After Respective Final Edits)

| Verification Suite | Scope & Command | Observed Result | Notes |
| --- | --- | --- | --- |
| Migration `20261214_0009` DDL & Parity | `alembic upgrade head --sql` + SQLite `0009 -> 0008 -> 0009` + `Base.metadata` check | **PASS** | Output: `ALEMBIC_0009_PARITY_AND_ROUNDTRIP_OK` (`task-3864`). |
| Backend Pytest Suite | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | **70 passed, 1 skipped** | Ran after final Python edit (`task-4033`). Live PG RLS skipped locally (`TEST_DATABASE_URL` unset on Windows). |
| 25-Case Handover Benchmark | `run_handover_onboarding_evaluation_benchmark(Path(...))` | **25 / 25 passed** | `citation_validity_rate=1.0`, `source_authorization_correctness=1.0`, `unsupported_claim_rate=0.0`, `abstention_correctness_rate=1.0`, `contradiction_preservation_rate=1.0`, `handover_completeness_rate=1.0`, `task_disposition_correctness=1.0`, `cross_tenant_leakage_count=0`, `private_data_leakage_count=0`, `approval_version_integrity=true`, `access_expiry_correctness=true`, `synthetic=true`, `semantic_support_proven=false`. *(Minor Windows note: `TemporaryDirectory.cleanup()` in ad-hoc CLI script hit a SQLite file-lock `PermissionError` after printing the JSON report; `pytest` `tmp_path` test passed cleanly.)* |
| Frontend Unit Tests | `npm test` (Vitest, `frontend/`) | **12 passed (2 files)** | Ran after final `src/` edit (`task-4019`), covering `oidc.test.ts` (2) and `App.test.tsx` (10). |
| TypeScript & Production Build | `npx tsc --noEmit` & `npm run build` | **PASS** | Zero TS errors; Vite transformed 1653 modules cleanly (`task-4019`). |
| Playwright Browser E2E | `npx playwright test --reporter=list` | **15 passed (15 / 15)** | Executed after installing Chromium `v1255` and fixing strict `.first()` locator in Journey F (`task-4059`). Includes `authorization.spec.ts` (4) + Journeys A–J (11, including 15-step **Journey J**). |

---

## 5. Known Limitations & Remaining Release Gates

1. **Live PostgreSQL 16 `NOBYPASSRLS` Execution (External CI Gate):** Local Windows environment has no PostgreSQL 16 instance, so `test_live_postgresql_rls_non_superuser_isolation` skipped locally. Approved GitHub Actions Ubuntu CI with PostgreSQL 16 + `INHERIT_REQUIRE_PG_RLS=1` is required to confirm migration `0009` and RLS policies live.
2. **Offline AI & Synthetic Evaluation (`synthetic=true`, `semantic_support_proven=false`):** The 25-case benchmark and Playwright Journey J execute deterministically against `MockAIProvider`; live BharatCode inference, commercial DPA/terms, and real LLM semantic accuracy remain disabled and unverified.

---

## 6. Next Action Required

- Review uncommitted Prompt 16 changes (`26` modified tracked files and `6` untracked Prompt 16 files, keeping `PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` untouched) and explicitly authorize a controlled commit & push to `origin/master` to trigger PostgreSQL 16 live CI verification.
