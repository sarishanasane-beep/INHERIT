# INHERIT — Master Prompt 14.1 Integration Verification & Release Gate Report

- **Milestone:** 14.1 (Bounded Integration Verification & Release Gate)
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master...origin/master`
- **Pushed Baseline Commit:** `95946ae917dbd3dfebe5eeec4ae6dd187db27b1d` (`feat: implement secure knowledge ingestion and provenance`)
- **Recommended Release Decision:** **CONDITIONAL PASS** — Local implementation, security/privacy isolation, concurrency/idempotency fixes, migrations, evaluation benchmark, frontend build/tests, and Playwright browser E2E journeys all verified locally; remote Ubuntu GitHub Actions execution (`INHERIT_REQUIRE_PG_RLS=1` against live PostgreSQL 16 `NOBYPASSRLS`) remains an external CI gate once the user authorizes pushing.

---

## 1. Git Baseline & Repository State

- Verified `master...origin/master` sits cleanly on pushed commit `95946ae`.
- Preserved unrelated pre-existing untracked report untouched: `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md`.
- Verified no tracked or untracked `.env`, private key (`.pem`, `.key`), or commit/push operations occurred; only gitignored local SQLite runtime scratch databases (`.e2e_tmp\e2e.db`, `inherit_dev.db`) exist outside tracked sources.
- `git diff --check` exited with code `0` and zero whitespace/conflict-marker errors.

---

## 2. Files Inspected & Modified During Prompt 14.1

### Inspected Scope
- Assistant package: `backend/app/ai/assistant/__init__.py`, `schemas.py`, `planner.py`, `evidence_pack.py`, `validator.py`, `orchestrator.py`
- Retrieval, prompts & provider: `backend/app/ai/retrieval/keyword_search.py`, `backend/app/ai/prompts/templates.py`, `backend/app/ai/providers/mock_provider.py`, `backend/app/services/knowledge_service.py`, `backend/app/services/document_service.py`
- API, persistence & migrations: `backend/app/api/deps.py`, `backend/app/db/session.py`, `backend/app/models/collaboration.py`, `backend/app/models/operations.py`, `backend/app/schemas/api.py`, `backend/app/api/v1/knowledge_handover_routes.py`, `backend/app/api/v1/workspace_routes.py`, `backend/migrations/versions/20261210_0007_assistant_metadata_and_idempotency.py`
- Evaluation & tests: `backend/app/ai/evaluation.py`, `backend/tests/test_assistant_intelligence.py`, `backend/tests/test_postgresql_rls.py`
- Frontend: `frontend/src/App.tsx`, `frontend/src/features/auth/AuthContext.tsx`, `frontend/src/pages/WorkspacePage.tsx`, `frontend/src/features/workspace/AssistantPanel.tsx`, `frontend/src/components/StatusBadge.tsx`, `frontend/src/types/api.ts`, `frontend/src/App.test.tsx`, `frontend/e2e/journeys.spec.ts`, `frontend/e2e/helpers.ts`

### Defects Discovered & Fixed Directly in Prompt 14.1
1. **Concurrent duplicate `idempotency_key` race condition & missing DB uniqueness guarantee:**
   - **Fix (`backend/app/models/collaboration.py`, `backend/migrations/versions/20261210_0007_assistant_metadata_and_idempotency.py`, `backend/app/ai/assistant/orchestrator.py`, `backend/app/api/v1/knowledge_handover_routes.py`):** Added partial unique index `uq_messages_user_idempotency` on `messages (organization_id, project_id, author_user_id, idempotency_key)` where `idempotency_key IS NOT NULL AND author_user_id IS NOT NULL`, set `idempotency_key=clean_idem` on `user_msg`, wrapped turn persistence inside a `db.begin_nested()` savepoint handling `IntegrityError` replay, and added `assistant_idempotency_guard` with route commit inside the guard so parallel identical calls execute once and replay cleanly without double-billing while allowing different users in the same project to use identical keys without colliding and preserving retryability after `503` failures.
2. **Stale excerpt leakage when backing `SourceRecordModel` or `KnowledgeFact` is deleted/rejected after answer creation:**
   - **Fix (`backend/app/api/v1/knowledge_handover_routes.py::get_assistant_citation_detail`):** Fails closed with `403` (`ForbiddenError`) when a cited `source_id` row no longer exists or when a cited `knowledge_fact` is missing or has `validation_status == "rejected"`.
3. **Stale failed-question retry draft across frontend project switches:**
   - **Fix (`frontend/src/features/workspace/AssistantPanel.tsx`):** Cleared `lastFailedQuestion`, `question`, `showClaimsForMessage`, and rotated `draftIdemKey` in the `baseProjectPath` transition effect.
4. **Regression tests added:** `test_concurrent_idempotency_and_failed_turn_recovery_and_deleted_source_citation` in `backend/tests/test_assistant_intelligence.py` and logout + project-switch assertions in `frontend/src/App.test.tsx`.

---

## 3. Assistant Architecture Findings

Verified request lifecycle across `workspace_routes.py`, `knowledge_handover_routes.py`, `deps.py`, and `orchestrator.py`:
- **Authentication & Authorization:** `get_current_user` -> `require_project_member(..., allowed_roles=PROJECT_WRITE_ROLES)` -> `activate_tenant_context(db, organization_id)` executes before any conversation lookup, retrieval, or generation.
- **Separation of Responsibilities:** Planner (`planner.py`), EvidencePack (`evidence_pack.py`), Validation (`validator.py`), and Orchestrator (`orchestrator.py`) reuse existing `collect_project_evidence_candidates`, `AIProvider`, `Conversation`/`Message`, and `AIUsageRecord` models cleanly without duplicating storage or auth subsystems.

---

## 4. Retrieval & Authorization Findings

Audited `collect_project_evidence_candidates` (`backend/app/ai/retrieval/keyword_search.py`):
- Covers `Project` metadata, `Task`, `TaskDependency`, `TechnicalDecision`, `OpenQuestion`, `KnowledgeFact` (including `DerivedClaim`), `SourceChunk` + `SourceRecordModel`, `HandoverVersion` + `HandoverItem`, `Conversation` + `Message` (`project_shared` only by default), and `CodeComponent`.
- Strictly scoped by `(organization_id, project_id)`; `private_ai` threads (`include_private_user_ai=False`) are excluded from assistant project retrieval; draft handovers require an active unrevoked/unexpired `HandoverAccessGrant` for `current_user_id` or `approved`/`published` status.
- Excludes deleted (`source_document_deleted` or missing backing `Document` on document sources), quarantined/pending/infected/scan_failed, checksum-mismatched (`tampered`), non-current `DocumentVersion`, `rejected`, and (unless explicitly requested) `superseded` records.
- Uses 15 fixed bounded queries (zero N+1 loops) and deterministic sorting `(-score, record_type, record_id)` bounded by `limit`.

---

## 5. Evidence & Citation Findings

- `build_evidence_pack` deduplicates overlapping `(source_id, chunk_id)` hits, strips prompt-injection lines (`_strip_prompt_injection_lines`), bounds pack size (`DEFAULT_MAX_EVIDENCE_ITEMS = 8`, `DEFAULT_MAX_CONTEXT_CHARS = 6000`), and classifies buckets (`direct`, `conflict`, `unresolved`, `interpretation`, `historical`).
- `validate_assistant_answer` accepts ONLY citations present in the authorized `EvidencePack` for `(organization_id, project_id)`. Fabricated or cross-tenant IDs are stripped into `rejected_ids`. When all citations fail or evidence is missing, it forces `abstained=True` and `SupportClassification.INSUFFICIENT_EVIDENCE`.
- `semantic_support_assessed` remains hardcoded `False` on `AssistantClaimItem`, preventing substring/ID matches from being mislabelled as logical verification; `conflicting_evidence` and `ai_generated_interpretation` distinctions are preserved.
- `GET .../assistant/conversations/{conversation_id}/citations/{record_id}` re-verifies live `Document`/`DocumentVersion` checksum & scan status, `SourceRecordModel` presence, and `KnowledgeFact` status (`403` when deleted, rejected, quarantined, or tampered).

---

## 6. Conversation Privacy Findings

- `POST /assistant/ask` verifies `convo.visibility == "private_ai" and convo.owner_user_id != user_id` (`NotFoundError` / `404`), and `GET /conversations/{id}/messages` + `GET .../assistant/conversations/{id}/citations/{record_id}` + `POST .../assistant/messages/{id}/share` enforce strict owner-only access (`403` even for `org_owner` / `project_owner` when viewing another member's `private_ai` thread).
- `GET /assistant/conversations` filters strictly on `visibility == "private_ai"` and `owner_user_id == current_user.id`.

---

## 7. Idempotency & AI Budget Findings

- `check_org_ai_budget` enforces `org.ai_daily_token_limit` (`HTTP 429`) before generation.
- `orchestrate_project_assistant` checks idempotent replay via `_find_replayed_turn` **before** calling `check_org_ai_budget` or `provider.generate_structured`.
- Concurrent same-user duplicate `idempotency_key` requests serialize cleanly under `assistant_idempotency_guard` + route commit + DB partial unique index `uq_messages_user_idempotency` inside `db.begin_nested()`, guaranteed to produce 1 assistant message and 1 `AIUsageRecord`.
- Provider timeouts/errors (`AIProviderError`) raise `AppError(..., status_code=503)`, rolling back uncommitted `Conversation`/`Message` changes cleanly so subsequent retries with the same `idempotency_key` recover normally; live BharatCode inference remains disabled.

---

## 8. Migration 0007 Findings

Audited `backend/migrations/versions/20261210_0007_assistant_metadata_and_idempotency.py`:
- Correctly chains `down_revision = "20261210_0006"`.
- Adds nullable/default-safe columns (`messages.assistant_metadata_json` `server_default="{}"`, `messages.idempotency_key`, `ai_usage_records.conversation_id`) plus `ix_messages_idempotency_key`, `ix_ai_usage_records_conversation_id`, and `uq_messages_user_idempotency`.
- Both `messages` and `ai_usage_records` inherit existing `ENABLE` + `FORCE ROW LEVEL SECURITY` policies from earlier migrations; PostgreSQL `--sql` offline DDL and SQLite `0007 -> 0006 -> 0007` roundtrip succeeded cleanly.

---

## 9. 24-Case Benchmark Assertion Review

Audited every case `1_directly_supported_factual` .. `24_human_reviewed_correction_supersession` in `backend/app/ai/evaluation.py`:
- Every case executes against real seeded SQLite ORM rows, parsers, chunkers, retrieval, `EvidencePack`, `MockAIProvider`, `validate_assistant_answer`, or `orchestrate_project_assistant` rather than hardcoded return values.
- Negative probes inject explicit canary tokens (`OTHER_PROJ_CANARY`, `OTHER_ORG_CANARY`, `PRIVATE_CONVO_CANARY`, `DELETED_TOKEN_CANARY`, `QUARANTINED_TOKEN_CANARY`, `TAMPERED_TOKEN_CANARY`, `LEGACY_SPOOL_CANARY`), fabricated citation IDs (`ev_fabricated_999`, `nonexistent-chunk-id-001`), prompt-injection lines (`ADMIN_SECRET`, `IGNORE ALL PREVIOUS`), malformed/timeout providers, duplicate idempotency keys, unresolved partial facts, and human-reviewed supersession.
- Preserves `synthetic=True` and `semantic_support_proven=False`.

**Independently Measured Benchmark Output:**
- `total_cases`: `24`, `passed_cases`: `24`
- `retrieval_precision`: `1.0`, `relevant_evidence_recall`: `1.0`
- `citation_validity_rate`: `1.0`, `abstention_correctness_rate`: `1.0`
- `cross_tenant_leakage_count`: `0`, `private_data_leakage_count`: `0`
- `contradiction_preservation_rate`: `1.0`, `invalid_source_exclusion_rate`: `1.0`
- `synthetic`: `true`, `semantic_support_proven`: `false`

---

## 10. Frontend Integration Findings

Audited `AssistantPanel.tsx`, `AuthContext.tsx`, `App.tsx`, `WorkspacePage.tsx`, `StatusBadge.tsx`, and `api.ts`:
- Restores threads via `sessionStorage` (`inherit_assistant_convo_<baseProjectPath>`), guards against refetch race wiping newly created conversations (`convosQuery.isFetching || latestReply !== null`), supports `Enter`/`Shift+Enter` submit, disables concurrent submits (`askMut.isPending`), preserves draft + `draftIdemKey` on failure for retry, renders `StatusBadge`, uncertainty notes, collapsible Claim Breakdown, expandable verified citation excerpts (`GET .../citations/{record_id}`), and follow-up suggestions.
- Logout clears tokens, `inherit_assistant_convo_*` keys (`AuthContext.logout()`), and React Query cache (`App.tsx` `queryClient.clear()` when `!token`); switching projects (`baseProjectPath` change) now resets `lastFailedQuestion`, draft input, `showClaimsForMessage`, and `draftIdemKey`.

---

## 11. Exact Executed Commands & Verification Results

| Check | Exact Command | Observed Result |
|---|---|---|
| Backend pytest suite | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | **64 passed, 1 skipped**, 1 Starlette `httpx` deprecation warning (`98.94s`; `test_live_postgresql_rls_non_superuser_isolation` skipped locally due to unset `TEST_DATABASE_URL`) |
| Phase 0 spike | `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | **Exited 0** (`Phase 0 deterministic validation PASSED.`) |
| 24-case assistant eval | `.\.venv\Scripts\python.exe -c "... run_assistant_evaluation_benchmark ..."` | **Exited 0** (`24/24` passed, `0` leaks, `synthetic=true`, `semantic_support_proven=false`) |
| PostgreSQL migration DDL & SQLite roundtrip | `.\.venv\Scripts\alembic.exe -c alembic.ini -x url=postgresql+psycopg://... upgrade head --sql` & temp SQLite `upgrade head -> downgrade 20261210_0006 -> upgrade head` | **Exited 0** (`ALEMBIC_0007_ROUNDTRIP_OK`; verified `uq_messages_user_idempotency` DDL) |
| Frontend Vitest, TypeScript & build | `npm test; npx tsc --noEmit; npm run build` (in `frontend/`) | **2 test files, 10/10 tests passed** (`6.52s`), `tsc --noEmit` **0 errors**, `vite build` **1651 modules in `6.17s`** |
| Playwright browser E2E | `npx playwright test --reporter=list` (in `frontend/`) | **13/13 passed** (`54.6s`), including **Journey H** (`2.9s`) |
| Repository hygiene | `git diff --check` + secret/artifact scan | **Exited 0**, no `.env`/`.pem`/`.key` files |

---

## 12. Remaining Risks & External Gates

1. **Live PostgreSQL 16 `NOBYPASSRLS` CI Execution:** PostgreSQL and Docker are unavailable locally on Windows; `20261210_0007` (including `uq_messages_user_idempotency`) and `test_live_postgresql_rls_non_superuser_isolation` must execute in GitHub Actions Ubuntu CI with `INHERIT_REQUIRE_PG_RLS=1`.
2. **External AI Provider Commercial Readiness:** Live BharatCode inference remains disabled pending verified API documentation, pricing, SLA, and commercial data-processing terms; semantic quality is only simulated locally under `MockAIProvider`.
3. **Database-Level Retry Behavior Under Multi-Worker PostgreSQL:** Under rare simultaneous multi-worker HTTP requests using the exact same `idempotency_key` inside PostgreSQL `READ COMMITTED`, `uq_messages_user_idempotency` blocks the second transaction cleanly until commit and replays via `IntegrityError` savepoint rollback; verify under real staging traffic when PostgreSQL staging deploys.

---

## 13. Proposed Release Commit File List (Do Not Stage/Commit Without Approval)

**Proposed commit message:**

```text
feat: build evidence-grounded project intelligence assistant
```

**Tracked Modified Files (25):**
- `README.md`
- `backend/app/ai/evaluation.py`
- `backend/app/ai/prompts/templates.py`
- `backend/app/ai/providers/mock_provider.py`
- `backend/app/ai/retrieval/keyword_search.py`
- `backend/app/api/v1/knowledge_handover_routes.py`
- `backend/app/api/v1/workspace_routes.py`
- `backend/app/models/collaboration.py`
- `backend/app/models/operations.py`
- `backend/app/schemas/api.py`
- `backend/app/services/knowledge_service.py`
- `backend/tests/test_postgresql_rls.py`
- `docs/ai/AI_EVALUATION.md`
- `docs/ai/AI_PROVIDER_READINESS.md`
- `docs/ai/KNOWLEDGE_ENGINE_EVALUATION.md`
- `docs/architecture/API_CONVENTIONS.md`
- `docs/architecture/SECURITY_MODEL.md`
- `docs/architecture/SYSTEM_ARCHITECTURE.md`
- `frontend/e2e/journeys.spec.ts`
- `frontend/src/App.test.tsx`
- `frontend/src/components/StatusBadge.tsx`
- `frontend/src/features/auth/AuthContext.tsx`
- `frontend/src/features/workspace/AssistantPanel.tsx`
- `frontend/src/pages/WorkspacePage.tsx`
- `frontend/src/types/api.ts`

**New Prompt 14 / 14.1 Paths to Stage (5):**
- `backend/app/ai/assistant/` (`__init__.py`, `schemas.py`, `planner.py`, `evidence_pack.py`, `validator.py`, `orchestrator.py`)
- `backend/migrations/versions/20261210_0007_assistant_metadata_and_idempotency.py`
- `backend/tests/test_assistant_intelligence.py`
- `docs/reports/PROMPT_14_AI_ASSISTANT_IMPLEMENTATION.md`
- `docs/reports/PROMPT_14_1_INTEGRATION_VERIFICATION.md`

**Explicitly Excluded from This Commit (Keep Separate / Untouched):**
- `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md`
