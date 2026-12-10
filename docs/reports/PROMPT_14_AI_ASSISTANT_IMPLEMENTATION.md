# INHERIT — Master Prompt 14 Implementation Report
- **Title:** Production AI Assistant & Project Intelligence Engine
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master` (local changes uncommitted per task boundaries; pushed baseline `95946ae917dbd3dfebe5eeec4ae6dd187db27b1d`, preserving pre-existing untracked `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md`)

---

## 1. Executive Summary & Verdict

INHERIT now includes an evidence-grounded, multi-tenant **AI Assistant & Project Intelligence Engine** integrated directly into its modular monolith, PostgreSQL RLS model, AI budget tracking, and React + TypeScript workspace UI:

```text
User Question (+ optional conversation_id & idempotency_key)
  -> RBAC + Private Thread Ownership Check (private_ai scoped to owner_user_id)
  -> Atomic Idempotency Replay Check (returns persisted turn with replayed=True before billing)
  -> Organization AI Budget Preflight
  -> Query Planner (normalize_query, classify_query_intent, extract_plan_tokens, build_retrieval_plan)
  -> Permission-Filtered Candidate Retrieval (collect_project_evidence_candidates across Docs,
     SourceChunks, Decisions, OpenQuestions, Tasks, TaskDependencies, Handovers, Conversations, CodeMap)
     [excludes deleted, quarantined, tampered/checksum_failed, superseded, rejected, cross-tenant, private]
  -> Budgeted Evidence Pack & Prompt-Injection Filtering (DEFAULT_MAX_EVIDENCE_ITEMS=8, 6000 chars)
  -> Isolated Prompt Blocks (<conversation_history>, <permitted_evidence>, <user_question>)
  -> AIProvider Synthesis (MockAIProvider / guarded BharatCodeDevProvider)
  -> Deterministic Post-Generation Validation (validate_assistant_answer; semantic_support_assessed=False)
  -> Assistant Turn Persistence (Message.assistant_metadata_json, Message.idempotency_key, AIUsageRecord)
```

- **Local Implementation Verdict:** `PHASE 5 ASSISTANT ENGINE LOCALLY VERIFIED` — All local backend unit/integration tests (`63 passed, 1 skipped` live PostgreSQL test), Phase 0 spike, Alembic migration `20261210_0007` DDL + SQLite upgrade/downgrade/upgrade roundtrip, 24-category synthetic assistant benchmark (`24/24 passed`), Vitest (`9/9 passed`), `tsc --noEmit` (`0` errors), Vite production build, and Playwright browser E2E suite (`13/13 passed` including **Journey H**) passed locally.
- **Environment-Gated External Dependencies:** Live PostgreSQL 16 `NOBYPASSRLS` execution (`TEST_DATABASE_URL` unset; PostgreSQL/Docker not installed on this Windows host) and live BharatCode external inference (disabled pending official API docs, rate limits, pricing, and commercial data-processing terms).

---

## 2. Implemented Architecture & Key Components

### A. Assistant Orchestration Package (`backend/app/ai/assistant/`)
- **`schemas.py`:** Strict `ConfigDict(extra="forbid")` Pydantic v2 schemas: `QueryIntent`, `SupportClassification`, `UNCERTAINTY_DESCRIPTIONS`, `RetrievalPlan`, `EvidenceItem`, `ExcludedEvidenceNote`, `EvidencePack`, `AssistantClaimItem`, `AssistantCitationRecord`, `AssistantStructuredAnswer`, and `RetrievalDiagnostics`.
- **`planner.py`:** Deterministic query normalization (`normalize_query`), intent classification (`classify_query_intent`), token extraction (`extract_plan_tokens`), and retrieval planning (`build_retrieval_plan`).
- **`evidence_pack.py`:** Deduplicated evidence assembly (`build_evidence_pack`, `assemble_evidence_context`), prompt-injection line stripping, and context bounds (`DEFAULT_MAX_EVIDENCE_ITEMS = 8`, `DEFAULT_MAX_CONTEXT_CHARS = 6000`).
- **`validator.py`:** Deterministic verification (`validate_assistant_answer`, `build_uncertainty_note`) stripping fabricated, cross-tenant, or invalid source references, enforcing explicit `insufficient_evidence` abstention when grounded evidence is absent, preserving `conflicting_evidence` / `partially_supported` / `ai_generated_interpretation` / `directly_supported` classifications, and keeping `semantic_support_assessed = False`.
- **`orchestrator.py`:** End-to-end turn execution (`orchestrate_project_assistant`, `check_org_ai_budget`, `record_assistant_usage`, `parse_message_assistant_metadata`, `AssistantTurnResult`) enforcing idempotent replay prior to AI budget deduction, `private_ai` owner checks, bounded conversation history, and fail-closed `HTTP 503` with zero billed tokens on provider errors.

### B. Retrieval & Prompt Hardening
- **`backend/app/ai/retrieval/keyword_search.py`:** Added `collect_project_evidence_candidates` extending permission-filtered retrieval to `Project`, `TaskDependency`, and approved/published or granted `HandoverVersion` / `HandoverItem` alongside existing `SourceChunk`, `Document`, `KnowledgeFact`, `DerivedClaim`, `Decision`, `OpenQuestion`, `Task`, `Conversation`, and `CodeMap` records, emitting non-sensitive exclusion diagnostics while preserving backward compatibility for `search_project_knowledge(...)`.
- **`backend/app/ai/prompts/templates.py` (`ASSISTANT_PROMPT_VERSION = "v2.0-assistant"`):** Enforces strict separation between instructions, `<conversation_history>`, `<permitted_evidence>`, and `<user_question>`.
- **`backend/app/ai/providers/mock_provider.py`:** Synthesizes structured `AssistantStructuredAnswer` outputs cleanly alongside extraction schemas (`claims`), keeping grounded response prefixes intact for deterministic verification.

### C. Schema, Migration & API Endpoints
- **ORM & Schemas:**
  - `backend/app/models/collaboration.py`: Added `Message.assistant_metadata_json` and `Message.idempotency_key`.
  - `backend/app/models/operations.py`: Added `AIUsageRecord.conversation_id`.
  - `backend/app/schemas/api.py`: Added additive `MessageOut` fields (`support_classification`, `uncertainty_note`, `citations`, `claims`, `follow_up_prompts`, `semantic_support_proven`, `abstained`, `evidence_count`) and `AssistantAskRequest.idempotency_key`.
- **Alembic Migration:** `backend/migrations/versions/20261210_0007_assistant_metadata_and_idempotency.py` (`revision = "20261210_0007"`, `down_revision = "20261210_0006"`). `backend/tests/test_postgresql_rls.py` updated to assert head `"20261210_0007"` and verify `403` isolation on private citation lookups.
- **API Routes (`workspace_routes.py`, `knowledge_handover_routes.py`, `knowledge_service.py`):**
  - `POST /api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask` returns grounded structured metadata and idempotent replays.
  - `GET /api/v1/organizations/{org_id}/projects/{proj_id}/conversations/{conversation_id}/messages` restores structured assistant metadata across reloads (`parse_message_assistant_metadata`).
  - `GET /api/v1/organizations/{org_id}/projects/{proj_id}/assistant/conversations/{conversation_id}/citations/{record_id}` re-validates private thread ownership and current source validity before returning excerpt provenance.
  - `GET /api/v1/organizations/{org_id}/projects/{proj_id}/assistant/diagnostics` exposes non-secret retrieval/planner diagnostics strictly in `development`/`test` environments (`404` otherwise).

### D. Frontend Workspace Experience
- **`frontend/src/features/workspace/AssistantPanel.tsx`:** Starter prompts, `Enter`/`Shift+Enter` submission, per-draft `idempotency_key`, error retry preserving unsent drafts, human-readable `SupportClassification` badges (`StatusBadge.tsx`), collapsible **Claim Breakdown**, expandable citation provenance via `GET .../citations/{record_id}`, follow-up prompt chips, and reload persistence with refetch guards (`convosQuery.isFetching || latestReply !== null`).
- **`frontend/src/features/auth/AuthContext.tsx` & `WorkspacePage.tsx`:** Clears `inherit_assistant_convo_*` session storage keys alongside React Query cache on `logout()`.

---

## 3. 24-Case Synthetic Assistant Evaluation (`MockAIProvider`)

Executed via `backend/app/ai/evaluation.py::run_assistant_evaluation_benchmark`:

| Metric | Measured Value |
|---|---:|
| `total_cases` | `24` |
| `passed_cases` | `24` |
| `retrieval_precision` | `1.0` |
| `relevant_evidence_recall` | `1.0` |
| `citation_validity_rate` | `1.0` |
| `abstention_correctness_rate` | `1.0` |
| `cross_tenant_leakage_count` | `0` |
| `private_data_leakage_count` | `0` |
| `contradiction_preservation_rate` | `1.0` |
| `invalid_source_exclusion_rate` | `1.0` |
| `synthetic` | `true` |
| `semantic_support_proven` | `false` |

Verified scenario keys: `1_directly_supported_factual`, `2_multi_source_factual`, `3_technical_decision_explanation`, `4_decision_supersession`, `5_contradictory_evidence`, `6_missing_evidence`, `7_ambiguous_question`, `8_unanswerable_question`, `9_cross_project_isolation`, `10_cross_organization_isolation`, `11_private_conversation_isolation`, `12_deleted_source_exclusion`, `13_quarantined_source_exclusion`, `14_tampered_source_exclusion`, `15_unsupported_citation_rejection`, `16_invalid_chunk_reference_rejection`, `17_incorrect_source_version_excluded`, `18_prompt_injection_in_document`, `19_prompt_injection_in_conversation`, `20_malformed_provider_response`, `21_provider_timeout`, `22_duplicate_request_idempotency`, `23_partial_answer_with_uncertainty`, `24_human_reviewed_correction_supersession`.

---

## 4. Verification Summary

| Check | Command | Outcome |
|---|---|---|
| Backend pytest suite | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | **63 passed, 1 skipped** (`test_live_postgresql_rls_non_superuser_isolation` skipped locally due to unset `TEST_DATABASE_URL`) |
| Phase 0 spike + Alembic `0007` + 24-case eval | `scripts/phase0_spike.py`, `alembic -x url=postgresql+psycopg://... upgrade head --sql`, temp SQLite `upgrade head -> downgrade 20261210_0006 -> upgrade head`, `run_assistant_evaluation_benchmark` | **Passed** (`ALEMBIC_0007_ROUNDTRIP_OK`, `24/24` eval cases) |
| Frontend tests & build | `npm test; npx tsc --noEmit; npm run build` | **2 test files, 9/9 passed**, `tsc --noEmit` **0 errors**, Vite build **1651 modules** |
| Playwright browser E2E | `npx playwright test --reporter=list` | **13/13 passed** (`53.3s`), including **Journey H** (citations, provenance drawer, abstention, reload persistence, private thread & citation `403`) |

> **Honest Limitations:**
> 1. Live PostgreSQL 16 `NOBYPASSRLS` migration & RLS execution did not run locally (`psql`/Docker unavailable on Windows) and remains pending remote GitHub Actions CI.
> 2. Semantic retrieval (`pgvector`/embeddings) and live BharatCode inference remain intentionally disabled pending real-team recall evidence and verified commercial/legal API terms.
