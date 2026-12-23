# INHERIT — PART 19.0: Proactive Project Intelligence & Knowledge Risk Detection
## Read-Only Architecture and Data Audit

- **Date:** 2026-12-18
- **Repository:** `D:\Projects\INHERIT` (`master`)
- **Verified Baseline Commit:** `9e37c0b83e1fab5f2f51451ff91f075b8dde36ca` (CI Run `50309201989` — `frontend`, `backend-and-rls`, `playwright-e2e` all `success`)
- **Alembic Head:** `20261218_0010`
- **Audit Mode:** Strictly read-only (no code, schema, dependency, configuration, or DB changes).

---

## 1. Executive Summary

INHERIT already possesses **strong deterministic foundations** for Part 19 across its relational data model, GitHub contribution analysis, member knowledge cards, bounded evidence retrieval, and permission-safe notifications. Most raw signals needed for Proactive Project Intelligence already exist in the database, though they are currently fragmented across domain modules (`github_analysis.py`, `handover_intelligence.py`, `workspace_routes.py`, `keyword_search.py`) and computed only on-demand rather than unified into a project-level risk, dependency, health, recommendation, and alert lifecycle.

**Key architectural conclusion:** Part 19 can reuse existing tenant-scoped models (`Task`, `TechnicalDecision`, `OpenQuestion`, `KnowledgeFact`, `Document`, `SourceRecordModel`, `CodeComponent`, `CodeRelationship`, `MemberKnowledgeCard`, `Handover`, `RepositoryCommit`, `RepositoryPullRequest`, `RepositoryChangedFile`, `ContributionLink`, `Notification`, `BackgroundJob`) and add at most lightweight, additive persistence for **persisted risk/alert acknowledgement & lifecycle** and optional **health/recommendation snapshots**, while keeping all measurable risk/dependency/health detection **100% deterministic** and restricting AI strictly to **evidence-backed summarization and recommendations**.

---

## 2. Current Architecture Overview

### Verified Existing Functionality
- **Backend (`backend/app/`):** FastAPI (`main.py`), SQLAlchemy 2 ORM (`models/`), transactional route wrapper (`TransactionalAPIRoute` in `api/deps.py`), RBAC (`security/rbac.py`), tenant-scoped lookup helper (`get_scoped_or_404` in `repositories/tenant.py`), and Alembic migrations (`20261209_0001` through `20261218_0010`).
- **Tenant Isolation & RLS:** Every tenant-owned table carries `organization_id` (`OrganizationOwnedMixin` in `db/base.py`), composite foreign keys `["organization_id", "project_id"] -> projects`, and PostgreSQL `ENABLE` + `FORCE ROW LEVEL SECURITY` policies (`20261209_0002_postgresql_rls.py`, refined in `20261209_0004`).
- **Frontend (`frontend/src/`):** React 18 + TypeScript + Vite + TanStack Query + Tailwind (`WorkspacePage.tsx`, 9 workspace panels under `features/workspace/`).
- **Infrastructure (`.github/workflows/ci.yml`, `docker-compose.staging.yml`, `worker/runner.py`):**
  - PostgreSQL 16 (CI) / 17.12 (local) with `NOBYPASSRLS` verification in CI (`test_postgresql_rls.py`).
  - No Redis in `docker-compose.staging.yml` (rate limiting is in-memory per process in `main.py`; worker uses PostgreSQL `SKIP LOCKED` in `worker/runner.py`).
  - Worker (`worker/runner.py`) polls `BackgroundJob` per organization inside `tenant_transaction(session_factory, org_id)`.

---

## 3. Existing Models and Relationships Relevant to Part 19

| Capability | Verified Existing Models & Fields | Location |
| :--- | :--- | :--- |
| **Tasks & Blockers** | `Task` (`status`, `priority`, `assignee_user_id`, `creator_user_id`, `due_date`, `updated_at`), `TaskDependency` (`task_id`, `depends_on_task_id`), `TaskHistory` | `backend/app/models/collaboration.py` |
| **Conversations** | `Conversation` (`visibility`: `project_shared \| private_ai`, `mode`: `general \| project_intelligence`, `owner_user_id`), `Message` (`shared_to_project`, `assistant_metadata_json`) | `backend/app/models/collaboration.py` |
| **Documents & Sources** | `Document` (`scan_status`, `parse_status`, `extraction_status`, `chunk_count`, `uploaded_by_user_id`), `DocumentVersion`, `SourceRecordModel` (`processing_status`, `origin`, `access_scope`), `SourceChunk` | `backend/app/models/knowledge.py` |
| **Knowledge & Conflicts** | `KnowledgeFact` (`record_kind`, `claim_type`, `origin`, `validation_status`, `review_status`, `source_ids_json`, `supporting_fact_ids_json`, `superseded_by_id`, `contradicts_fact_ids_json`, `chunk_id`), `CorrectionRequest` | `backend/app/models/knowledge.py` |
| **Decisions & Questions** | `TechnicalDecision` (`status`, `author_user_id`, `supporting_source_ids_json`, `updated_at`), `OpenQuestion` (`status`: `open \| in_progress \| resolved \| closed`, `priority`, `assigned_user_id`) | `backend/app/models/knowledge.py` |
| **Code Map & Cards** | `CodeComponent` (`owner_user_id`, `component_type`, `repo_path`, `verification_status`), `CodeRelationship` (`source_component_id`, `target_component_id`, `verification_status`), `MemberKnowledgeCard` (`user_id`, `responsibilities_json`, `owned_components_json`, `open_work_json`, `card_payload_json`, `last_refreshed_at`) | `backend/app/models/knowledge.py` |
| **GitHub Intelligence** | `ProjectRepository`, `RepositorySyncRun`, `RepositoryCommit` (`author_login`, `author_name`, `committed_at`, `classification_tags_json`), `RepositoryPullRequest` (`state`, `is_merged`, `author_login`), `RepositoryChangedFile` (`file_path`, `categories_json`), `ContributionLink` (`contribution_type`, `target_type`, `link_status`, `origin`) | `backend/app/models/github.py` |
| **Handovers & Grants** | `Handover` (`departing_user_id`, `incoming_user_id`, `reviewer_user_id`, `expected_transition_date`, `status`), `HandoverVersion` (`is_immutable`, `status`), `HandoverItem` (`task_id`, `disposition`, `ownership_confirmed`), `HandoverAccessGrant` (`expires_at`, `revoked_at`, `expiry_notified_at`) | `backend/app/models/handover.py` |
| **Alerts, Jobs & Audit** | `Notification` (`recipient_user_id`, `event_type`, `resource_type`, `resource_id`, `idempotency_key`, `is_read`, `read_at`), `BackgroundJob` (`job_type`, `status`, `idempotency_key`), `AuditLog`, `AIUsageRecord` | `backend/app/models/operations.py` |

---

## 4. Existing Frontend Capabilities

- **Project Overview (`OverviewTeamPanel.tsx`, `workspace_routes.py` `/overview`):** Displays project metadata, clickable count cards (`tasks_total`, `tasks_active`, `tasks_blocked`, `decisions`, `open_questions`, `documents`, etc.), new-project checklist, shared discussions, and team/member cards. *Gap:* No project health summary, no proactive risk panel, and no dependency concentration view.
- **GitHub Intelligence (`GithubIntelligencePanel.tsx`):** Already renders `KnowledgeRiskSignal` items returned by `GET /github/repositories` (`risk_signals`), showing `severity`, `title`, `description`, `subject_ref`. *Gap:* Scoped only to GitHub sync signals; cannot be dismissed/acknowledged or linked to non-GitHub risks.
- **Notifications (`WorkspacePage.tsx` lines 345–397):** Sidebar displays top 5 notifications (`unreadNotifCount` badge, `Mark read`, and quick navigation for `handover*` and `*task*` event types). *Gap:* No dedicated notifications/alerts drawer, no acknowledge/dismiss/resolve lifecycle, and no deep-linking to Knowledge/Decisions/Code Map/Risk items.
- **Handover & Onboarding (`HandoversOnboardingPanels.tsx`, `OnboardingPanel.tsx`):** Renders 14-section handover intelligence, member cards, and Day-1/Week-1 onboarding plans.

---

## 5. Existing Workers and Notification Mechanisms

- **Worker (`worker/runner.py`):**
  - Polls `BackgroundJob` per `Organization` via `claim_and_process_next_job` (`FOR UPDATE SKIP LOCKED` on PostgreSQL) and executes inside `tenant_transaction(session_factory, org_id)`.
  - Currently supports document scan, document ingestion, knowledge extraction, and GitHub sync jobs.
  - **Gap (Partially Implemented / Proposed):** `worker/runner.py` has **no built-in cron/periodic scheduler** for evaluating project risks on a time cadence (only reactive job polling). Periodic evaluation would require either a lightweight periodic job enqueuer/beat loop or event-driven evaluation on mutations (uploads, syncs, task/decision/handover updates) plus optional staleness checks.
- **Notifications (`services/audit.py` `create_notification`, `core_routes.py` `/notifications`):**
  - Enforces `uq_notifications_org_recipient_idem` (`organization_id`, `recipient_user_id`, `idempotency_key`) for deduplication.
  - Explicitly forbids private content excerpts in `Notification.message`.
  - **Gap:** Only tracks `is_read` / `read_at`; lacks `dismissed_at`, `resolved_at`, `severity`, `expires_at`, and project-scoped alert filtering.

---

## 6. Knowledge Risk Detection Feasibility Matrix

| Risk Category | Status | Available Deterministic Evidence | Remaining Gaps |
| :--- | :--- | :--- | :--- |
| **Missing owners** | **Verified (Partial)** | `Task.assignee_user_id is None`, `OpenQuestion.assigned_user_id is None`, `CodeComponent.owner_user_id is None` (already flagged in `github_analysis.py` `unowned_module` for select types). | Need unified check across all `Task`, `OpenQuestion`, `CodeComponent`, and `HandoverItem` (`proposed_owner_user_id is None`). |
| **Outdated / stale knowledge** | **Proposed (Data Exists)** | `Document.updated_at`, `SourceRecordModel.updated_at`, `TechnicalDecision.updated_at`, `KnowledgeFact.superseded_by_id`, `RepositoryCommit.committed_at`. | No defined staleness thresholds or cross-check detecting e.g. `CodeComponent` modified in recent commits after linked `Document`/`TechnicalDecision` `updated_at`. |
| **Conflicting knowledge** | **Verified (Data Exists)** | `KnowledgeFact.validation_status == "contradicted"`, `KnowledgeFact.contradicts_fact_ids_json`, `CorrectionRequest.status == "pending"`. | Already tracked in `knowledge_service.py` and `evidence_pack.py`, but not surfaced as project-wide proactive risk alerts. |
| **Unsupported / unverified claims** | **Verified (Data Exists)** | `KnowledgeFact.origin == "ai_generated_interpretation"`, `validation_status == "unresolved"`, `review_status == "pending"`, `source_ids_json == "[]"`, `TechnicalDecision.supporting_source_ids_json == "[]"`. | Need unified aggregation distinguishing "AI interpretation awaiting review" from "missing source support". |
| **Unresolved questions & blocked tasks** | **Verified (Data Exists)** | `OpenQuestion.status.in_(("open", "in_progress"))`, `Task.status == "blocked"`, `Task.due_date < now`, `TaskDependency` pointing to blocked/open tasks. | Not yet aggregated into a unified risk feed with severity and owner routing. |
| **Knowledge concentrated around one member** | **Partially Implemented** | `MemberKnowledgeCard` (`assemble_member_knowledge_card_data` in `handover_intelligence.py`) already maps per-member tasks, decisions, components, facts, and GitHub commits/PRs. | Need cross-member comparison (e.g., single-owner concentration on critical components/decisions/files) without ranking/scoring people punitively. |
| **Incomplete handover coverage** | **Verified (Partial)** | `Handover` (`status`, `expected_transition_date`), `HandoverItem` (`ownership_confirmed`), `MemberKnowledgeCard` coverage payload. | No proactive alert when a member has high concentration or an approaching `expected_transition_date` with `draft`/unconfirmed items. |

---

## 7. Knowledge Dependency Mapping Feasibility

- **Explicit Relationships (Verified):**
  - `User` → `Task` (`Task.assignee_user_id`, `Task.creator_user_id`) & `TaskDependency`.
  - `User` → `TechnicalDecision` (`TechnicalDecision.author_user_id`).
  - `User` → `OpenQuestion` (`OpenQuestion.assigned_user_id`).
  - `User` → `CodeComponent` (`CodeComponent.owner_user_id`).
  - `User` → `Handover` (`departing_user_id`, `incoming_user_id`, `reviewer_user_id`) & `HandoverItem.proposed_owner_user_id`.
  - `User` → `Document` (`uploaded_by_user_id`).
- **Inferred Relationships (Partially Implemented — Must Be Labelled Inferred):**
  - `User` → `RepositoryCommit` / `RepositoryPullRequest` / `RepositoryChangedFile`: Currently matched heuristically by `_member_matches_github_author(user, author_login, author_name)` in `handover_intelligence.py` (lines 388–401) using email local-part, `display_name`, and `external_subject`. **Limitation:** Email/name heuristics can false-match or miss unlinked GitHub handles unless explicit GitHub identity mapping exists.
  - `User` → `KnowledgeFact`: No `author_user_id` column on `KnowledgeFact`; attribution is indirect via `SourceRecordModel` → `Document.uploaded_by_user_id` or `TechnicalDecision.author_user_id` or `ContributionLink`.
  - `User` → Technical Areas (`CodeComponent` / directories): Explicit via `CodeComponent.owner_user_id`; inferred via commit file touches + `_member_matches_github_author`.
- **Policy Requirement:** Every dependency edge returned by Part 19 must carry `origin: "explicit" | "inferred"` and `evidence_ids` so inferred GitHub/area concentration is never presented as a verified organizational assignment.

---

## 8. Project Health Assessment Proposal (Explainable, No Arbitrary Weights)

Instead of an opaque 0–100 score with arbitrary weights, compute a **deterministic, criteria-based Health Assessment** with explicit status bands (`healthy | needs_attention | at_risk | insufficient_data`) and per-dimension indicators:

1. **Work Execution Continuity:** Blocked tasks (`Task.status == "blocked"`), overdue open tasks (`due_date < now`), unassigned active tasks.
2. **Decision & Question Hygiene:** Open/in-progress `OpenQuestion` count (especially `high`/`urgent`), `TechnicalDecision` in `proposed` state or lacking `supporting_source_ids_json`.
3. **Knowledge Verification & Conflicts:** Contradicted `KnowledgeFact` count, pending `CorrectionRequest` count, unreviewed AI interpretations (`origin == "ai_generated_interpretation"` and `review_status == "pending"`), failed/quarantined documents (`scan_status != "clean"` or `parse_status == "failed"`).
4. **Continuity & Concentration Coverage:** Unowned critical `CodeComponent`s (`owner_user_id is None`), single-member concentration on active components/decisions/open tasks, draft/unapproved `Handover`s with unconfirmed `HandoverItem`s.
5. **Missing Data / False-Positive Guard:** If a project has zero tasks, zero documents, and zero synced repos, report `insufficient_data` rather than `healthy` or `at_risk` so empty/new projects don't trigger false alarms.

---

## 9. Proactive Alert Architecture

- **Reuse `Notification` (`models/operations.py`) + Dedicated `ProjectRiskAlert` (or extended `Notification`):**
  - Extending or pairing `Notification` with a project-scoped `ProjectRiskAlert` (or `risk_key` + `status`: `open | acknowledged | dismissed | resolved`, `severity`, `evidence_refs_json`, `fingerprint`, `expires_at`) is cleaner than overloading `Notification` alone, because:
    - Risk alerts are **project-level** state (one risk fingerprint deduplicated across the project, with per-user or project-admin acknowledgement/dismissal/resolution), whereas `Notification` is **per-recipient** delivery.
    - When a risk resolves deterministically (e.g., an unowned `CodeComponent` gets an `owner_user_id`, or a `blocked` task is resolved), the `ProjectRiskAlert` transitions automatically to `resolved`!
- **Triggering Strategy:**
  - **Event-driven (Primary):** Enqueue a debounced/idempotent `evaluate_project_risks` `BackgroundJob` on key mutations (document scan/extraction complete, GitHub sync complete, task blocked, contradiction detected, handover created).
  - **Periodic staleness sweep (Optional/Secondary):** A lightweight periodic check in `worker/runner.py` (using a time-bucketed `idempotency_key` such as `risk-eval:{project_id}:{YYYY-MM-DD}`) for time-based risks (overdue tasks, stale docs, expiring `HandoverAccessGrant`s).
- **Anti-Noise & Deduplication:** Fingerprint each risk (`{risk_type}:{subject_type}:{subject_id}`) so re-evaluation updates `last_detected_at` without creating duplicate `Notification`s (reusing `uq_notifications_org_recipient_idem`). Respect `dismissed` cooldowns unless severity escalates.
- **Permissions:** Only `PROJECT_STANDARD_ROLES` (excluding `incoming_member` unless explicitly granted!) receive/view project-wide risk alerts; `Notification.message` must never include private content excerpts.

---

## 10. AI vs. Deterministic Processing Boundaries

- **Strictly Deterministic (No LLM):**
  - All risk detection rules, thresholds, staleness checks, conflict counts, missing-owner checks, dependency graph extraction (explicit vs. inferred), and project health indicator calculations.
  - All alert deduplication, lifecycle transitions, and recipient authorization.
- **AI-Assisted (Optional / Bounded, `Part 19.4`):**
  - Summarizing an already-detected deterministic risk/health snapshot into concise, human-readable **next-step recommendations**.
  - Must pass the deterministic `RiskFinding` / `ProjectHealthSnapshot` as bounded `EvidencePack`-style inputs, validate every cited `evidence_id` / `record_id` deterministically (reusing `validate_assistant_answer` patterns), label AI-generated recommendations clearly (`origin="ai_generated_interpretation"`), and degrade gracefully to deterministic template recommendations when `AIProvider` is unavailable or `mock`.

---

## 11. Security and Privacy Assessment

1. **Cross-Tenant Isolation:** All new queries, services, background jobs, and any new table (`project_risk_alerts` if added) MUST carry `organization_id`, composite FK `["organization_id", "project_id"]`, and `ENABLE` + `FORCE ROW LEVEL SECURITY` in PostgreSQL.
2. **Private Conversation Isolation:** `Conversation` rows with `visibility == "private_ai"` (and `mode == "general"` or `mode == "project_intelligence"`) MUST NEVER be read by the Risk Engine, Dependency Mapper, Health Assessor, or Proactive Alerts. Only `visibility == "project_shared"` or `Message.shared_to_project == True` may enter project intelligence.
3. **Quarantined / Deleted / Tampered Documents:** Reuse `_is_source_retrieval_allowed` (`keyword_search.py`) and `scan_status == "clean"` checks so quarantined/deleted documents are flagged only by safe metadata (`document_id`, `scan_status`) without exposing their contents.
4. **Incoming Member Scoping:** `incoming_member` users only hold grant-scoped handover access (`HandoverAccessGrant`) and MUST NOT see organization/project-wide proactive alerts or full dependency maps (`require_project_member(..., allowed_roles=PROJECT_STANDARD_ROLES)`).
5. **Worker Context:** `worker/runner.py` already executes per `organization_id` inside `tenant_transaction(...)`; any Part 19 job must follow the exact same pattern.

---

## 12. Existing Capabilities to Reuse

- `backend/app/integrations/github_analysis.py`: `compute_knowledge_risk_signals`, `classify_file_path`, `KnowledgeRiskSignal`.
- `backend/app/services/handover_intelligence.py`: `_load_permitted_project_corpus`, `_member_matches_github_author`, `assemble_member_knowledge_card_data`.
- `backend/app/ai/retrieval/keyword_search.py`: `_is_source_retrieval_allowed`.
- `backend/app/ai/assistant/validator.py`: Deterministic citation/evidence ID validation.
- `backend/app/services/audit.py`: `create_notification` (with idempotency key) and `record_audit_log`.
- `worker/runner.py`: `enqueue_tenant_job`, `tenant_transaction`, `claim_and_process_next_job`.
- `backend/app/api/v1/workspace_routes.py`: `get_project_overview` (`/overview`).

---

## 13. Genuine Gaps Requiring Implementation

1. Unified **Deterministic Knowledge Risk Engine** combining Tasks, Decisions, OpenQuestions, Documents/Ingestion, KnowledgeFacts/Corrections, GitHub, CodeMap, and Handovers (currently only GitHub has `compute_knowledge_risk_signals`).
2. Cross-member **Knowledge Dependency & Concentration Mapper** distinguishing `explicit` vs. `inferred` edges.
3. Explainable **Project Health Assessment** service + endpoint (with `insufficient_data` guard).
4. **Proactive Alert Lifecycle** (fingerprint deduplication, `acknowledge` / `dismiss` / `resolve`, auto-resolution, and permission-safe `Notification` dispatch).
5. **Evidence-Backed AI Recommendation** layer grounded strictly in deterministic risk/health outputs with deterministic fallback.
6. **Frontend UI** for Project Health, Risk Feed, Dependency/Bus-Factor view, and Alert management.

---

## 14. Recommended Part 19 Phase Breakdown (Refined)

The proposed sequence is sound with one small refinement: **combine or tightly sequence Deterministic Risk Engine (19.1), Dependency Mapping (19.2), and Project Health (19.3)** before adding AI Recommendations (19.4) and Proactive Alerts (19.5), because Health depends on both Risk + Dependency outputs, and Alerts depend on stable Risk fingerprints:

- **Part 19.0 (Complete):** Read-only architecture and data audit.
- **Part 19.1:** Deterministic Knowledge Risk Engine (unifying all 7 risk categories + API).
- **Part 19.2:** Knowledge Dependency & Concentration Mapping (`explicit` vs. `inferred` edges + API).
- **Part 19.3:** Explainable Project Health Intelligence (criteria-based indicators + `/health-assessment` API).
- **Part 19.4:** Evidence-Backed AI Recommendations (grounded strictly in 19.1–19.3 outputs, deterministic fallback).
- **Part 19.5:** Proactive Alert & Notification Lifecycle (additive migration if `project_risk_alerts` table is added + RLS policy + worker job `evaluate_project_risks` + acknowledge/dismiss/resolve).
- **Part 19.6:** Frontend Product Experience (Overview health banner, Risk & Alerts panel, Dependency Map view, Notification actions).
- **Part 19.7:** Security, reliability, benchmarks, Playwright E2E, and final PostgreSQL 16 CI verification.

---

## 15. Risks, Dependencies, and Acceptance Criteria

- **False-Positive Fatigue:** Mitigated by `insufficient_data` guard on empty projects, explicit thresholds, fingerprint deduplication, and `dismiss` support.
- **Inferred Identity Mismatch:** GitHub author matching via `_member_matches_github_author` is heuristic; must always be labelled `inferred`.
- **LLM Unavailability:** External BharatCode availability (`503` observed in Part 18.5) must never break deterministic risk, dependency, health, or alert features.
- **Acceptance Criteria:** Every risk/dependency/health/recommendation item traces to permitted `evidence_ids`, passes `NOBYPASSRLS` PostgreSQL 16 RLS tests, leaks zero `private_ai` or cross-tenant data, and degrades gracefully without an LLM.

---

## 16. Explicit List of Things That Should NOT Be Built Yet

- Do **not** build an arbitrary 0–100 numeric "member performance score" or rank individual developers (explicitly forbidden by `compute_knowledge_risk_signals` docstring and INHERIT's continuity philosophy).
- Do **not** add Redis, Celery, or external message brokers (existing `BackgroundJob` + PostgreSQL `SKIP LOCKED` is sufficient).
- Do **not** build external email/Slack/webhook alert delivery in Part 19 (reuse in-app `Notification` + project alert feed first).
- Do **not** build private GitHub OAuth/App token ingestion (INHERIT uses read-only public GitHub sync).
- Do **not** auto-mutate project records (tasks, decisions, ownership) via AI without explicit human confirmation.
