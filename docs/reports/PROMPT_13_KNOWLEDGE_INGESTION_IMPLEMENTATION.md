# INHERIT — Master Prompt 13 Implementation Report
- **Title:** Production Knowledge Ingestion, Evidence Pipeline & Project Intelligence
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master` (local changes uncommitted per task boundaries; baseline pushed commit `ca10942badbeab5a43d4a76847ad932e9baa5f7f`)

---

## 1. Executive Summary & Readiness Verdict

INHERIT now executes a complete, tenant-isolated, deterministic knowledge ingestion and evidence pipeline across **PDF**, **DOCX**, **TXT**, **Markdown (`.md`)**, **CSV** (plus existing JSON/YAML) uploads:

```text
Upload -> MIME/Magic/ZIP-Bomb Security Guard -> Malware Scan Gate
  -> Deterministic Multi-Format Parser (pypdf / python-docx+defusedxml / csv / utf-8)
  -> Offset-Exact Source Chunker -> Background Worker (async / retry / cancel)
  -> Multi-Candidate Extraction + Deterministic Span Validation & Contradiction Detection
  -> Permission-Filtered Chunk Retrieval & Provenance Citations + Human Review Lifecycle
```

- **Local Implementation Verdict:** `PHASE 4 PARTIALLY COMPLETE` (all local parsing, chunking, worker lifecycle, extraction, deterministic span verification, contradiction preservation, human review, 12-category known-answer benchmark, frontend UI, Vitest unit tests, production build, and Playwright browser E2E journeys verified locally; live PostgreSQL 16 RLS execution and live BharatCode network inference remain environment-gated pending PostgreSQL CI execution and verified provider API terms).

---

## 2. Architecture & Component Summary

### A. Ingestion Security & Multi-Format Parsing
- **Upload Security (`backend/app/security/uploads.py`):**
  - Supports `.docx` (`application/vnd.openxmlformats-officedocument.wordprocessingml.document`, plus strict `application/zip` allowed only for `.docx`) alongside `.pdf`, `.txt`, `.md`, `.csv`, `.json`, `.yaml`, `.yml`.
  - Enforces bounded DOCX ZIP inspection (max 512 entries, max 30 MiB uncompressed XML/archive bytes, max 50x expansion ratio, path-traversal blocking) and rejects binary magic headers (`MZ`, `\x7fELF`, `%PDF-`, `PK`) disguised inside plain-text/CSV/Markdown extensions.
- **Deterministic Parsers (`backend/app/ingestion/parsers.py`, `PARSER_VERSION="1.0.0"`):**
  - `parse_pdf_bytes`: uses `pypdf>=5,<8` (`7.3.1` installed in `.venv`), extracts page-attributed segments up to `max_parse_pages=200`, flags encrypted PDFs (`failed`) and image-only/empty PDFs (`no_meaningful_text`) without fake facts.
  - `parse_docx_bytes`: runs `defusedxml>=0.7,<1` (`0.7.1`) XML XXE/entity preflight across XML ZIP entries, then extracts headings, paragraphs, and table rows via `python-docx>=1.1,<2` (`1.2.0`) with section labels.
  - `parse_csv_bytes`: normalizes headers and rows into structured `Row N: header=val | ...` statements with row-range provenance.
  - `parse_text_or_markdown_bytes`: normalizes Markdown headings into section-attributed text segments and enforces strict `max_extracted_chars=500_000` and `parse_timeout_seconds=15.0` bounds (`backend/app/core/config.py`).
- **Offset-Exact Chunker (`backend/app/ingestion/chunking.py`, `CHUNKER_VERSION="1.0.0"`):**
  - Produces bounded chunks carrying `page_number`, `section_title`, `row_range`, `start_char`, `end_char`, `token_estimate`, and SHA-256 `checksum`.
  - Enforces the invariant `normalized_text[start_char:end_char] == chunk.content`.

### B. Data Model, Alembic Migration & Tenant Isolation
- **ORM (`backend/app/models/knowledge.py`):**
  - Added `SourceChunk` (`source_chunks`) with unique `(document_version_id, chunker_version, chunk_index)` constraint (`uq_source_chunk_version_index`), composite `(organization_id, project_id)` FK to `projects`, and FK to `source_records` and `document_versions`.
  - Added ingestion provenance fields on `Document`, `DocumentVersion`, `SourceRecordModel`, and `KnowledgeFact` (`parse_status`, `extraction_status`, `parser_version`, `chunker_version`, `chunk_count`, `ingestion_error`, `chunk_id`, `location_label`).
- **Migration (`backend/migrations/versions/20261210_0006_ingestion_chunks_and_provenance.py`):**
  - Adds all schema columns, foreign keys, indexes, and PostgreSQL `ENABLE` + `FORCE ROW LEVEL SECURITY` tenant policy on `source_chunks`.
- **Deletion Hygiene (`backend/app/services/document_service.py`):**
  - `delete_project_document` clears dependent `SourceChunk` rows cleanly before removing `DocumentVersion` records (verified with zero `SAWarning`s across test runs), and `upload_project_document` rejects duplicate checksum uploads with HTTP 409 unless `allow_duplicate=True`.

### C. Background Worker & Document Lifecycle
- **Worker Execution (`worker/runner.py`):**
  - Added `ingest_document_version` job handler and `retry_tenant_job` helper alongside `cancel_tenant_job`, strictly scoped by `organization_id` via `tenant_transaction`, re-verifying active project write membership inside savepoint isolation.
  - Added optional dependency-injected `settings: Settings | None = None` on `process_single_job` and `claim_and_process_next_job` for isolated tests while preserving default `get_settings()` in runtime deployments.
- **API Endpoints (`backend/app/api/v1/workspace_routes.py`, `knowledge_handover_routes.py`):**
  - Updated `POST /documents` (`allow_duplicate`, `auto_extract`, `run_async`), added `GET /documents/{document_id}/chunks`, `POST /documents/{document_id}/reprocess`, `GET /jobs`, `POST /jobs/{job_id}/retry`, `POST /jobs/{job_id}/cancel`, `GET /sources/{source_id}/chunks`, `POST /knowledge/facts/{fact_id}/review`, and `POST /knowledge/interpretations`.

### D. Knowledge Extraction, Deterministic Validation & Retrieval
- **Provider & Extraction (`backend/app/ai/providers/mock_provider.py`, `backend/app/services/knowledge_service.py`):**
  - Upgraded `MockAIProvider.generate_structured` to extract up to 8 distinct verbatim spans while ignoring structural headers (`[Page N]`, `[Section: ...]`) and common prompt-injection lines.
  - Wired deterministic contradiction linking (`detect_contradictions`, mutual `contradicts_fact_ids_json`), duplicate claim suppression on re-extraction, human review transitions (`confirm_human_reviewed`, `mark_contradicted`, `mark_unresolved`), explicit `DerivedClaim` interpretations (`ai_generated_interpretation`), and `semantic_support_assessed=False` distinction preserved throughout.
- **Permission-Filtered Retrieval (`backend/app/ai/retrieval/keyword_search.py`):**
  - Excludes `superseded`/`rejected` facts, quarantined/tampered documents, and `queued`/`parse_failed`/`no_meaningful_text` sources while ranking matching `SourceChunk`s per permitted source and surfacing `chunk_id` and `location_label` in citations.

### E. Frontend UX (`frontend/src/features/workspace/`)
- **Documents (`DocumentsPanel.tsx`):** Multi-format upload support (`.pdf,.docx,.txt,.md,.csv,.json,.yaml,.yml`), async ingestion & auto-extract toggles, parse/extraction/scan badges, error banners, `Inspect Chunks` viewer, `Extract / Reprocess` (`Retry Ingestion` on failure), and live `Ingestion & Background Jobs` queue (`Retry Job` / `Cancel Job`).
- **Knowledge (`KnowledgePanel.tsx`) & Assistant (`AssistantPanel.tsx`):** Exact quote span highlighting (`Exact span match at char ...` + `Matched quote:`), contradiction/validation/claim-type filters, `Confirm Human Review` / `Flag Contradicted` / `Mark Unresolved` actions, and chunk `location_label` tags on citations.

---

## 3. Verification Results (Latest Runs After Final Code Edits)

| Verification Check | Command | Observed Result | Scope / Notes |
|---|---|---|---|
| **Backend Pytest Suite** | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | **59 passed, 1 skipped**, exit `0` | 60 collected; `test_live_postgresql_rls_non_superuser_isolation` skipped locally because `TEST_DATABASE_URL` is unset (no local PostgreSQL server). Offline PostgreSQL RLS & FK test passed. |
| **12-Category Knowledge Benchmark** | `run_known_answer_benchmark` (via `pytest` & Python) | **12 / 12 passed**, `semantic_support_proven: false` | Covers supported facts, missing evidence, contradictions, superseded exclusion, duplicates, short span, bad source ID, bad span, cross-project rejection, prompt injection + derived boundary, abstention, malformed response. |
| **Phase 0 Deterministic Spike** | `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | **PASSED**, exit `0` | 10 project sources, 1 external, 6 extracted claims, 1 derived interpretation, 4/4 negative probes blocked. |
| **Alembic Migrations** | Offline `--sql` (`postgresql+psycopg`) + temp SQLite roundtrip | **PASS (`ALEMBIC_ROUNDTRIP_OK`)**, exit `0` | Verified `upgrade head` -> `downgrade 20261209_0005` -> `upgrade head` including `20261210_0006`. |
| **Frontend Vitest Unit Suite** | `npm test` (in `frontend/`) | **8 passed (2 files)**, exit `0` | Includes OIDC security tests and new chunk inspection / job retry / human review test in `App.test.tsx`. |
| **Frontend Production Build** | `npm run build` (`tsc -b && vite build`) | **PASS**, exit `0` (`built in 4.24s`) | 1651 modules transformed cleanly with zero TypeScript errors. |
| **Playwright E2E Suite** | `npx playwright test --reporter=list` (in `frontend/`) | **12 passed (52.0s)**, exit `0` | Covers authorization/privacy specs + Journeys A–F + Journey G (CSV upload, chunk inspector `rows 1-1`, duplicate HTTP 409 alert, `Exact span match`, human review reload persistence). |

---

## 4. Remaining Environment / External Gates

1. **Live PostgreSQL 16 RLS Execution:** Verify `20261210_0006` and `source_chunks` RLS policies against real PostgreSQL 16 under a restricted `NOSUPERUSER` + `NOBYPASSRLS` role in GitHub Actions CI (`INHERIT_REQUIRE_PG_RLS=1`).
2. **External AI Provider Commercial & Documentation Readiness:** `BharatCodeDevProvider` passed offline contract tests via `httpx.MockTransport`, while live inference remains disabled until official BharatCode endpoint specs, model identifiers, and commercial data-processing terms are confirmed.
3. **Scanned/Image-Only PDFs (OCR) & Embeddings:** Image-only PDFs fail safely as `no_meaningful_text` (no OCR dependency bundled). Hybrid vector search (`pgvector`) remains deferred per `ADR-002`.
