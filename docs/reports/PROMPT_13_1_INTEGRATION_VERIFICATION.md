# INHERIT — Master Prompt 13.1 Integration Verification & Closure Report

- **Audit Target:** Prompt 13 (Production Knowledge Ingestion, Evidence Pipeline & Project Intelligence)
- **Repository:** `D:\Projects\INHERIT`
- **Branch / Tracking:** `master...origin/master`
- **Committed Baseline:** `ca10942badbeab5a43d4a76847ad932e9baa5f7f` (`ca10942`)
- **Closure Recommendation:** **CONDITIONAL PASS**

---

## 1. Repository Baseline & Git Status
- **Branch & Remote:** `master` synchronized cleanly against `origin/master` at `ca10942badbeab5a43d4a76847ad932e9baa5f7f` (`git status --short --branch` clean relative to uncommitted Prompt 13 changes).
- **Working Tree State:** Uncommitted Prompt 13 + Prompt 13.1 changes across **28 modified tracked files** (27 Prompt 13 files + `frontend/src/App.tsx` added during Prompt 13.1) and **7 untracked files/directories**:
  - `backend/app/ai/evaluation.py`
  - `backend/app/ingestion/__init__.py`, `parsers.py`, `chunking.py`
  - `backend/migrations/versions/20261210_0006_ingestion_chunks_and_provenance.py`
  - `backend/tests/test_knowledge_benchmark.py`
  - `backend/tests/test_knowledge_ingestion_pipeline.py`
  - `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md`
  - `docs/reports/PROMPT_13_KNOWLEDGE_INGESTION_IMPLEMENTATION.md`
  - Plus this report (`docs/reports/PROMPT_13_1_INTEGRATION_VERIFICATION.md`).
- **Hygiene Check:** `git diff --check` exited `0`. Zero `.env`, secrets, private keys, test databases (`.db`), or cache folders are tracked or staged. No `git commit`, `git push`, `git reset`, `git clean`, or deployment operations were performed.

---

## 2. Files Reviewed and Modified in Prompt 13.1
Inspected all modified and untracked Prompt 13 files across backend models, migration `0006`, parsers/chunker, upload guards, document/knowledge services, retrieval, API routes, worker runner, tests, CI workflow (`.github/workflows/ci.yml`), and frontend (`App.tsx`, `AuthContext.tsx`, `WorkspacePage.tsx`, `DocumentsPanel.tsx`, `KnowledgePanel.tsx`, `AssistantPanel.tsx`).

**Targeted Prompt 13.1 modifications made (defect fixes & regression tests only):**
1. [backend/app/security/uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py)
2. [backend/app/ingestion/parsers.py](file:///D:/Projects/INHERIT/backend/app/ingestion/parsers.py)
3. [backend/app/services/document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py)
4. [backend/app/api/v1/workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py)
5. [frontend/src/App.tsx](file:///D:/Projects/INHERIT/frontend/src/App.tsx)
6. [backend/tests/test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py)
7. [backend/tests/test_knowledge_ingestion_pipeline.py](file:///D:/Projects/INHERIT/backend/tests/test_knowledge_ingestion_pipeline.py)
8. [frontend/src/App.test.tsx](file:///D:/Projects/INHERIT/frontend/src/App.test.tsx)

---

## 3. Migration Review Findings (`20261210_0006_ingestion_chunks_and_provenance.py`)
- **Revision Chain:** Correctly depends on `20261209_0005` (`down_revision = "20261209_0005"`). Upgrade and downgrade both execute cleanly (`upgrade head -> downgrade 20261209_0005 -> upgrade head` verified locally via temporary SQLite database and offline PostgreSQL DDL generation via `alembic -x url=postgresql+psycopg://... upgrade head --sql`).
- **ORM Parity & Tenant Foreign Keys:**
  - `SourceChunk` (`source_chunks`) matches [knowledge.py](file:///D:/Projects/INHERIT/backend/app/models/knowledge.py) with composite FK `(["organization_id", "project_id"], ["projects.organization_id", "projects.id"], ondelete="CASCADE")`, FKs to `organizations`, `documents`, `document_versions`, and `source_records` (`ON DELETE CASCADE`), unique index `uq_source_chunk_version_index` (`source_id`, `chunker_version`, `chunk_index`), and individual column indexes on tenant/document/version/source keys.
  - `knowledge_facts.chunk_id` uses `fk_knowledge_facts_chunk_id` (`ON DELETE SET NULL`), preserving fact history even if chunks are regenerated or removed.
- **Document Statuses & Reprocessing Consistency:** Verified non-nullable defaults (`parse_status="pending"`, `extraction_status="pending"`, `chunk_count=0`) on `documents` and `document_versions`. Fixed a stale-chunk edge case in `_persist_parsed_chunks` where forced reprocessing producing `failed` or `no_meaningful_text` did not previously purge old `SourceChunk` rows for that `source_id`.

---

## 4. PostgreSQL RLS Verification Evidence
- **Static Migration SQL Verification:** `test_offline_postgresql_migration_sql_contains_rls_and_fks` passed, verifying that Alembic generates `ALTER TABLE "source_chunks" ENABLE ROW LEVEL SECURITY;`, `ALTER TABLE "source_chunks" FORCE ROW LEVEL SECURITY;`, and policy `source_chunks_tenant_isolation` bound to `NULLIF(current_setting('app.current_organization_id', true), '')` (`USING` and `WITH CHECK`).
- **Live PostgreSQL CI Test Extension:** Audit identified that `test_live_postgresql_rls_non_superuser_isolation` in [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) previously checked `pg_class` RLS flags on `source_chunks` without exercising runtime SQL isolation on `source_chunks`. Extended the live `NOBYPASSRLS` suite to seed a `source_chunks` row in Org A and verify:
  - Missing tenant context fails closed (`count(*) == 0` on `source_chunks`).
  - Cross-tenant `SELECT`, `INSERT` (`WITH CHECK`), `UPDATE`, and `DELETE` fail/return `0` under Org B context.
  - Cross-tenant composite FK (`org-rls-a` + `proj-rls-b` on `source_chunks`) raises `IntegrityError`.
  - Authenticated `/documents/{id}/chunks` read + wrong-org `404` + worker execution under `NOBYPASSRLS`.
- **Local Limitation (Honest Disclosure):** Local Windows environment has no PostgreSQL instance (`psql`/`docker` absent, `TEST_DATABASE_URL` unset), so `test_live_postgresql_rls_non_superuser_isolation` **skipped locally** (`1 skipped`). Existing `.github/workflows/ci.yml` sets `INHERIT_REQUIRE_PG_RLS: "1"` against PostgreSQL 16 and will fail CI if skipped; live execution awaits push to CI.

---

## 5. Ingestion Security Findings
- **Parser Bounds & Safety ([parsers.py](file:///D:/Projects/INHERIT/backend/app/ingestion/parsers.py)):**
  - `parse_pdf_bytes`: Enforces `%PDF-` signature, rejects encrypted PDFs (`failed`), bounds pages (`max_parse_pages=200`), character count (`max_extracted_chars=500_000`), and monotonic wall-clock timeout (`15.0s`), returning explicit `no_meaningful_text` for blank/image-only PDFs.
  - `parse_docx_bytes`: Runs `defusedxml.ElementTree.fromstring` XXE preflight, rejects unsafe ZIP paths (`/` / `\` prefix or `..` segments), limits entries (`<= 512`) and ratio (`<= 50.0`), requires `word/document.xml`, and never executes macros/scripts.
  - `parse_csv_bytes` & `parse_text_or_markdown_bytes`: Reject null bytes, disguised binary headers (`MZ`, `\x7fELF`, `%PDF-`, `PK\x03\x04`), and non-UTF-8 payloads in [uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py), bounding extracted output and sanitizing parser exception messages (`type(exc).__name__` only).
- **Fixed ZIP Header Spoofing Defect ([uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py), [parsers.py](file:///D:/Projects/INHERIT/backend/app/ingestion/parsers.py)):** Previously checked only attacker-declared `info.file_size` and skipped compression ratio when `info.compress_size == 0`, while calling unbounded `zf.read(...)`. Both modules now reject `info.file_size > 0 and info.compress_size <= 0` and stream-read compressed ZIP entries bounded by remaining `MAX_DOCX_UNCOMPRESSED_BYTES` (`30 MiB`), verified with a compressed XML-bomb regression test.

---

## 6. Knowledge & Evidence Integrity Findings
- Verified end-to-end provenance from normalized document text to `SourceChunk` (`normalized_text[start_char:end_char] == chunk.content`), SHA-256 checksums on uploaded blobs (`version.checksum`), scan digests (`scan_checksum`), normalized text (`content_checksum`), and chunks.
- Verified Pass 1 -> Pass 2 flow in [knowledge_service.py](file:///D:/Projects/INHERIT/backend/app/services/knowledge_service.py): model extraction candidate status is forced to `UNRESOLVED` before `validate_extracted_claim`, keeping `semantic_support_assessed=False` on deterministic substring matches.
- Verified `DerivedClaim` creation and review transitions enforce `origin="ai_generated_interpretation"` and never promote interpretations to `verified_against_source`.
- Verified mutually linked contradictions (`contradicts_fact_ids_json`), duplicate claim suppression on re-extraction, history-preserving supersession (`superseded_by_id`), and exclusion of `superseded`, `rejected`, `quarantined_*`, `parse_failed`, `no_meaningful_text`, `queued`, and deleted records in [keyword_search.py](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py).
- Confirmed **12 / 12** deterministic known-answer benchmark categories pass ([evaluation.py](file:///D:/Projects/INHERIT/backend/app/ai/evaluation.py), `semantic_support_proven=False`).

---

## 7. Worker & API Integration Findings
- Worker jobs (`ingest_document_version`, `extract_source_knowledge`, `scan_document_version`) enforce `organization_id` tenant isolation (`tenant_transaction`), atomic claim `UPDATE ... WHERE status IN ('queued','retry_scheduled') AND attempt_count < max_attempts`, savepoint rollback, bounded retries (`retry_tenant_job`), and safe cancellation (`cancel_tenant_job`).
- All new endpoints (`/documents/{id}/chunks`, `/documents/{id}/reprocess`, `/jobs`, `/jobs/{id}/retry`, `/jobs/{id}/cancel`, `/sources/{id}/chunks`, `/knowledge/facts/{id}/review`, `/knowledge/interpretations`) enforce `require_project_member` RBAC + `activate_tenant_context` + bounded `limit`/`offset` pagination (`le=200`).
- **Fixed Settings Propagation Defect ([workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py)):** Passed injected `settings=settings` into all three `background_tasks.add_task(process_single_job, ...)` call sites (`upload_document`, `reprocess_document`, `retry_project_job`), verified with `test_async_upload_auto_dispatch_uses_injected_settings`.

---

## 8. Frontend Integration Findings
- Verified [DocumentsPanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/DocumentsPanel.tsx) renders accurate `parse_status`, `extraction_status`, `scan_status`, error banners, chunk inspector (`Inspect Chunks` -> page/section/row provenance), async/auto-extract controls, and job retry/cancel actions against the exact backend contracts.
- Verified [KnowledgePanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/KnowledgePanel.tsx) and [AssistantPanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/AssistantPanel.tsx) surface exact-span highlights (`Exact span match at char ...` + `<mark>`), chunk citations, contradiction warnings, and human review persistence across reload (`Confirm Human Review`, `Flag Contradicted`, `Mark Unresolved`).
- **Fixed Session Cache Leakage Defect ([App.tsx](file:///D:/Projects/INHERIT/frontend/src/App.tsx)):** Added `useEffect(() => { if (!token) { queryClient.clear(); } }, [token]);` inside `AppRoutes` so sign-out or 401 expiry immediately clears in-memory React Query tenant caches across account switches without requiring a full browser refresh (regression assertion added in [App.test.tsx](file:///D:/Projects/INHERIT/frontend/src/App.test.tsx)).

---

## 9. Exact Test Commands & Observed Results (After Final Edits)

| Suite / Check | Exact Command | Observed Output | Status |
|---|---|---|---|
| **Backend Pytest Suite** | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | `60 passed, 1 skipped, 1 warning in 86.45s` (`test_live_postgresql_rls_non_superuser_isolation` skipped because `TEST_DATABASE_URL` unset) | **PASS (local; PG live gated on CI)** |
| **Phase 0 Spike** | `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | `Phase 0 deterministic validation PASSED.` (exit `0`) | **PASS** |
| **Alembic Offline PG SQL** | `.\.venv\Scripts\python.exe -m alembic -x url=postgresql+psycopg://postgres:postgres@localhost:5432/inherit upgrade head --sql` | Generated `20261209_0001` through `20261210_0006` cleanly (exit `0`) | **PASS** |
| **Alembic SQLite Roundtrip** | Temp SQLite `upgrade head -> downgrade 20261209_0005 -> upgrade head` | `ALEMBIC_ROUNDTRIP_OK` (exit `0`) | **PASS** |
| **Frontend Vitest Suite** | `npm test` (in `frontend/`) | `Test Files 2 passed (2)`, `Tests 8 passed (8)` (exit `0`) | **PASS** |
| **TypeScript Type Check** | `npx tsc --noEmit` (in `frontend/`) | Zero errors (exit `0`) | **PASS** |
| **Frontend Production Build** | `npm run build` (in `frontend/`) | `1651 modules transformed`, `built in 4.84s` (exit `0`) | **PASS** |
| **Playwright Browser E2E** | `npx playwright test --reporter=list` (in `frontend/`) | `12 passed (49.6s)` — `authorization.spec.ts` + Journeys A–G (exit `0`) | **PASS** |
| **Repository Hygiene** | `git status --short --branch; git diff --check` | Zero whitespace/conflict markers, zero secret/DB leaks (exit `0`) | **PASS** |

---

## 10. Remaining Risks & External Dependencies
1. **Live PostgreSQL 16 Migration & `source_chunks` RLS Gate (Required for Full Closure):** Not runnable in this Windows environment (`psql`/`docker` unavailable locally). Must run cleanly on Ubuntu PostgreSQL 16 in GitHub Actions (`INHERIT_REQUIRE_PG_RLS=1`).
2. **External BharatCode AI Provider:** Live external inference remains intentionally disabled pending official BharatCode API documentation, commercial agreements, and privacy/data-processing terms. Offline mock provider and `httpx.MockTransport` contract tests (`test_bharatcode_dev_provider_contract_and_failure_guards`) pass.
3. **Scanned/Image-Only PDFs & Semantic Embeddings:** Scanned PDFs without text layers safely transition to `no_meaningful_text` (no OCR bundled). Semantic/vector retrieval (`pgvector`) remains deferred per `ADR-002`.

---

## 11. Summary of Fixes Made in Prompt 13.1
1. Tightened DOCX ZIP entry checks (`file_size > 0 and compress_size <= 0` rejection + bounded decompressed XML/entry reads) in `uploads.py` and `parsers.py`, plus XML-bomb regression test in `test_knowledge_ingestion_pipeline.py`.
2. Cleared stale `SourceChunk`s on failed/no-text forced reprocessing in `document_service.py` + regression check in `test_knowledge_ingestion_pipeline.py`.
3. Propagated injected `settings` to `BackgroundTasks` worker execution in `workspace_routes.py` + regression test `test_async_upload_auto_dispatch_uses_injected_settings`.
4. Cleared `queryClient` on sign-out / 401 session expiry in `frontend/src/App.tsx` + regression assertion in `App.test.tsx`.
5. Extended `test_postgresql_rls.py` live `NOBYPASSRLS` checks to cover `source_chunks` reads, writes, updates, deletes, composite FK, and `/documents/{id}/chunks`.

---

## 12. Explicit Prompt 13 Closure Recommendation

**Verdict:** **CONDITIONAL PASS**

Prompt 13 implementation is technically sound, security-hardened, and verified across all local backend, migration, benchmark, Vitest, TypeScript build, and Playwright browser E2E checks. Under Prompt 13.1 Section 14, full closure requires PostgreSQL 16 migration (`20261210_0006`) and `source_chunks` `NOBYPASSRLS` verification to execute in CI.

**Exact Next Action:** Review the uncommitted Prompt 13 + 13.1 diff, approve a release commit on `master` and push to `origin/master` to execute GitHub Actions (`backend-and-rls`, `frontend`, `playwright-e2e`) with `INHERIT_REQUIRE_PG_RLS=1`.
