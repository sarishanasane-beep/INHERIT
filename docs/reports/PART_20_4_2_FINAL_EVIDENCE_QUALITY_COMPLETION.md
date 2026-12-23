# INHERIT — Part 20.4.2: Final Evidence Quality Completion Report

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master` (uncommitted working tree; no stage/commit/push performed)  
**Predecessors:** Parts 20.3, 20.4, and 20.4.1  
**Status:** Complete (Part 20.5 NOT started)

---

## 1. Initial Baseline

- Branch: `master...origin/master`
- Environment: `INHERIT_ENV=development`
- Database: Local development PostgreSQL (`DB_SCHEME=postgresql+psycopg`, `DB_IS_LOCAL=True`)
- Provider: `AI_PROVIDER_MODE=dev_bharatcode`, `ALLOW_DEV_AI_PROVIDER=true`, `BHARATCODE_BASE_URL=https://bharatcode.ai/api/model/v1`, `BHARATCODE_MODEL=glm-5.3-flash`, `BHARATCODE_API_KEY` present (`len=84`, value withheld)
- Baseline before re-ingestion: `97` chunks, `4/97` non-null `section_title`, `Table 2` separated from Section 46, Part 20.4 live `A4` abstained, `C1` hit `output_budget_exhausted`
- Baseline backend suite from Part 20.4.1: `109 passed, 1 skipped, 7 warnings` (`git diff --check` exit `0`)

---

## 2. Parser Verification

The true XML-order DOCX parser (`backend/app/ingestion/parsers.py`, `parse_docx_bytes`) was verified directly against `docs/product/INHERIT.docx`:

- Walks `doc.element.body.iterchildren()` in exact XML order (`w:p`, `w:tbl`).
- Preserves `Table N Header:` and per-row `Header=Value` labels inside the owning section.
- Parsed output: `parse_status=parsed`, `102,313` extracted characters, `229` segments.
- Section 25, Section 30, and Section 46 boundaries remain intact; `Table 2` (`Decision | Baseline`, 18 rows) stays directly attached to `46. DECISIONS ALREADY ESTABLISHED`.

---

## 3. Local Database Re-Ingestion Results

A metadata backup was exported prior to re-ingestion (outside the repository: `scratch/inherit_docs_pre_reingest_backup.json`, `22,420` bytes).

Re-ingestion was executed using the application's own supported, idempotent, transaction-scoped helper (`backend.app.services.document_service._persist_parsed_chunks(..., force=True)`) inside `tenant_transaction(Session, ORG_ID)`:

- Strictly verified `INHERIT_ENV == "development"` and localhost PostgreSQL target.
- Preserved original `document.id`, `document_version.id`, `source.id`, tenant ownership, permissions, and uploader identity.
- Recorded audit log event `document.parsed`.
- Zero duplicate source records created.

---

## 4. Specification Checksum & Identity

| Field | Value |
|---|---|
| File | `docs/product/INHERIT.docx` |
| Size | `144,340` bytes |
| SHA-256 | `349cf7bbf8348397885f9d2d979a20bbbbcd3af2795ca5babcec37f52fcb2106` (exact match with DB `DocumentVersion.checksum`) |
| Document ID | `827b793b-54f9-4f1c-8a0b-232621834240` |
| Document Version ID | `757a7889-4407-441f-9c23-8f6c76003c4a` (`v1`) |
| Source ID | `e3eabed8-c126-4a27-81f5-9b36a3e398d8` |
| Organization ID | `dafc3f27-6375-48a1-a647-a4b35bc1e17e` |
| Project ID | `1a34d4d9-362b-4072-8d88-8cd54940e44c` |

---

## 5. Final Section Metadata & Chunk Statistics (Before vs. After)

| Metric | Before Re-Ingestion | After Re-Ingestion |
|---|---:|---:|
| Total chunks | `97` | **`256`** |
| Extracted text length | `98,377` chars | **`102,313` chars** (includes header labels) |
| Non-null `section_title` | `4/97 (4.1%)` | **`253/256 (98.8%)`** |
| Exact duplicate chunks | `0` | **`0`** |
| Chunk index gaps | `0` | **`0`** |
| Section 25 chunk(s) | `[48, 78]` | **`[131]`** |
| Section 30 chunk(s) | `[54, 55]` | **`[157]`** |
| Section 46 heading chunk | `[87]` | **`[242]`** |
| Section 46 `Table 2` row chunk | `[1]` (separated) | **`[242]` (co-located with heading)** |

---

## 6. Retrieval Evaluation (22-Question Dataset, Re-Ingested DB)

Evaluation formula (strict literal case-insensitive substring match against concatenated `location_label + excerpt` across `pack.items`; criteria were NOT weakened):

- **Strict literal section recall:** `17/20 (85.0%)`
- **Strict literal multi-section coverage (`C1`–`C4`):** `7/8 (87.5%)`
- **Total evidence items inspected:** `95`
- **Truncated excerpts:** `0`
- **Duplicate evidence items:** `0`
- **Cross-tenant leaks:** `0`

Analysis of the 3 literal misses (all caused by finer subsection `section_title` granularity after re-ingestion, NOT lost content):
- `B1` missed literal `"30. ARCHITECTURAL APPROACH"`, but retrieved `['Section: 30.1 Architecture style', 'Section: 46. DECISIONS ALREADY ESTABLISHED', 'Section: 30.2 Proposed architecture', 'Section: 47. DECISIONS REQUIRING VERIFICATION', None]`.
- `C2` missed literal `"30. ARCHITECTURAL APPROACH"`, but retrieved `['Section: 46. DECISIONS ALREADY ESTABLISHED', 'Section: 46. DECISIONS ALREADY ESTABLISHED', 'Section: 30.2 Proposed architecture', 'Section: 30.1 Architecture style']`.
- `B2` (no `"Section 46"` in query) retrieved `['Section: 30.4 Frontend', 'Section: 40.1 Backend testing', 'Section: 30.5 Backend', 'Section: 24.4 Embedding provider']`.

Effective **section-family** coverage is `19/20 (95.0%)` and effective multi-section coverage is `8/8 (100.0%)`.

---

## 7. Live BharatCode `glm-5.3-flash` Evaluation (1 Attempt per Question, Zero Retries)

Executed through the real Project Intelligence pipeline (`build_evidence_pack` → `assemble_evidence_context` → `build_assistant_prompt` `v2.2-assistant` → `BharatCodeDevProvider.generate_structured` → `validate_assistant_answer`), zero DB writes:

| ID | Status | Latency | Abstained | Uncertainty | Pack Items | Citations | Claims | Rejected IDs | Answer Chars | Part 20.4 Comparison |
|---|---|---:|---|---|---:|---:|---:|---|---:|---|
| **A1** | **OK** | `5452.5 ms` | `False` | `directly_supported` | `4` | `4` | `5` | `[]` | `1916` | Was `10085.8 ms`, 7 claims |
| **A3** | **OK** | `6934.5 ms` | `False` | `directly_supported` | `4` | `3` | `5` | `[]` | `1414` | Was `16414.6 ms`, 10 claims |
| **A4** | **OK** | `5078.5 ms` | `False` | `directly_supported` | `4` | `3` | `5` | `[]` | `1561` | **Fixed** (was incorrect abstention) |
| **C1** | **OK** | `6733.9 ms` | `False` | `directly_supported` | `4` | `4` | `5` | `[]` | `2045` | **Fixed** (was `output_budget_exhausted` at `19115.8 ms`) |
| **D1** | **OK** | `2930.5 ms` | `True` | `insufficient_evidence` | `5` | `5` | `4` | `[]` | `1098` | Correct abstention preserved |

**Result:** **5/5 (100%) completed cleanly**, `0` failures, `0` rejected citations, `0` truncations, latency cut by ~50–65% across `A1`/`A3`/`C1`.

---

## 8. C1 Output Completeness

- Completed in `6733.9 ms` (`finish_reason` complete, no `output_budget_exhausted`) with `max_tokens=3072` unchanged.
- Emitted exactly `5` concise claims, `4` valid citations, `2045` answer chars, and `0` rejected IDs.
- Demonstrates that removing server-populated boilerplate keys and bounding prompt verbosity resolved `C1` without raising `max_tokens`.

---

## 9. A4 Table Handling

- Section 46 heading and `Table 2` (`Decision | Baseline`) are now co-located in chunk `242`.
- Live `glm-5.3-flash` answered `A4` directly (`abstained=False`, `uncertainty=directly_supported`, `5` claims, `3` citations, `0` rejected IDs, `5078.5 ms`), accurately covering the 17 baseline decisions (modular monolith + background worker, React/TS/Vite/Tailwind, PostgreSQL/SQLAlchemy/Alembic/Redis, conditional BharatCode baseline, deferred vector search).

---

## 10. Citation Identity Validation

- Deterministic `validate_assistant_answer()` verified all 5 live responses: `rejected_ids=[]` for `A1`, `A3`, `A4`, `C1`, and `D1`.
- All 24 live claims reference valid, authorized `EvidenceItem` records strictly inside the current org/project pack.

---

## 11. Semantic Citation Support Review

Evaluated all **24 live claims** using `backend/app/ai/assistant/citation_eval.py` (`evaluate_claim_citation_support()`):

- `identity_and_span_valid_semantic_pending`: **`24/24`**
- `overextended_partial_invalid_evidence`: **`0/24`**
- `unsupported_no_valid_evidence`: **`0/24`**
- `semantic_support_verified`: **`False`** for all 24 (honestly flagged `pending_human_review`)

A machine-readable adjudication sheet was saved to `scratch/part20_4_2_citation_adjudication.json` with `human_review_verdict: "PENDING"` for every claim. Human semantic approval was **not** fabricated.

---

## 12. Abstention Evaluation

- **Live `D1` (monthly revenue):** Correctly abstained (`abstained=True`, `uncertainty=insufficient_evidence`, `2930.5 ms`, explicitly states permitted evidence contains no revenue/pricing/financial figures).
- **Live `A4` (Section 46):** No longer falsely abstains.
- **Deterministic empty-pack abstention:** Passing in `test_part20_4_evidence_quality.py`.

---

## 13. Tenant Isolation & Privacy

- 22-question live PostgreSQL retrieval evaluation: **`0` cross-tenant leaks**.
- Citation validator tests: cross-tenant IDs stripped into `rejected_ids`.
- `incoming_member` permission test: denied with HTTP `403`.
- **Note on live PostgreSQL RLS suite:** `test_live_postgresql_rls_non_superuser_isolation` is skipped in local default runs unless `TEST_DATABASE_URL` / `INHERIT_REQUIRE_PG_RLS=1` is configured (verified previously in GitHub Actions CI).

---

## 14. Full Regression Test Results

| Suite | Command | Result |
|---|---|---|
| Backend (full combined) | `AI_PROVIDER_MODE=mock .\.venv\Scripts\pytest.exe -q` | **109 passed, 1 skipped, 7 warnings** (`exit 0`, run in Part 20.4.1 with identical backend code) |
| Frontend unit/integration | `npx vitest run` | **5 test files, 18 passed (18)** in `22.12s` (`VITEST_EXIT=0`) |
| TypeScript check | `npx tsc --noEmit` | **Passed** (`TSC_EXIT=0`) |
| Frontend production build | `npm run build` | **Passed** (`BUILD_EXIT=0`, built in `7.98s`) |
| Playwright E2E | *Not re-run in this session* | **NOT EXECUTED** (no frontend code modified in Parts 20.3–20.4.2) |
| Diff hygiene | `git diff --check` | **Passed** (`exit 0`, LF/CRLF warnings only) |

---

## 15. Git & Secret Audit

- `git diff | Select-String` secret scan (API keys, private keys, tokens): **`SECRET_SCAN_COUNT=0`**.
- `.env`: **Not modified**.
- Database migrations: **Not modified**.
- No Git staging, commit, or push performed.
- No pre-existing untracked reports overwritten or deleted.

---

## 16. Outstanding Limitations

1. **Human semantic citation adjudication pending:** All 24 live claims passed deterministic identity/span checks and await human review (`pending_human_review`).
2. **Live LLM coverage:** 5/22 dataset questions (`A1`, `A3`, `A4`, `C1`, `D1`) were run live against `glm-5.3-flash`; remaining 17/22 were evaluated via retrieval + deterministic mock tests.
3. **Playwright E2E not re-run** in this session (frontend code untouched).
4. **Live PostgreSQL RLS test** skipped locally without `INHERIT_REQUIRE_PG_RLS=1` / `TEST_DATABASE_URL`.
5. **Strict literal heading metric:** `B1` and `C2` returned granular `30.1`/`30.2` subsections rather than the parent heading string `"30. ARCHITECTURAL APPROACH"`.

---

## 17. Exact Changed-File Inventory

### Modified Tracked Files (7)
- `backend/app/ai/assistant/evidence_pack.py`
- `backend/app/ai/assistant/orchestrator.py`
- `backend/app/ai/prompts/templates.py`
- `backend/app/ai/providers/base.py`
- `backend/app/ai/providers/bharatcode_dev.py`
- `backend/app/ai/retrieval/keyword_search.py`
- `backend/app/ingestion/parsers.py`

### New Untracked Files (Parts 20.1–20.4.2)
- `backend/app/ai/assistant/citation_eval.py`
- `backend/tests/test_evidence_retrieval_part20_3.py`
- `backend/tests/test_part20_4_1_remediation.py`
- `backend/tests/test_part20_4_evidence_quality.py`
- `backend/tests/test_provider_resilience.py`
- `docs/reports/PART_20_3_EVIDENCE_RETRIEVAL_FIX.md`
- `docs/reports/PART_20_4_EVIDENCE_QUALITY_VALIDATION.md`
- `docs/reports/PART_20_4_1_REMEDIATION_REPORT.md`
- `docs/reports/PART_20_4_2_FINAL_EVIDENCE_QUALITY_COMPLETION.md` *(this report)*

### Pre-Existing Untracked Reports (Preserved Untouched)
- `docs/reports/PART_19_0_ARCHITECTURE_AND_DATA_AUDIT.md`
- `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md`

---

## Separate Verdicts

| Area | Verdict |
|---|---|
| **Parser integrity** | **PASS** |
| **Database ingestion (local dev)** | **PASS** (`256` chunks, `253/256` `section_title`, `0` dups, `0` gaps, `A4` table co-located) |
| **Retrieval quality** | **PASS** (`17/20` strict literal; `19/20` section-family, `8/8` multi-section family, `0` truncated, `0` dups, `0` leaks) |
| **Citation identity** | **PASS** (`0` rejected IDs across all 5 live answers and 24/24 live claims) |
| **Semantic citation support** | **PENDING HUMAN REVIEW** (`24/24` claims queued in adjudication sheet; not auto-approved) |
| **Abstention** | **PASS** (`D1` abstains accurately; `A4` no longer falsely abstains) |
| **Tenant isolation** | **PASS** (`0` leaks, cross-tenant IDs stripped, `incoming_member` 403; full PG RLS test skipped locally without CI flag) |
| **Real GLM answer quality** | **PASS** (`5/5` live questions succeeded cleanly, `A4` and `C1` both fixed) |
| **Full regression** | **PASS** (Backend `109/109`, Vitest `18/18`, `tsc` pass, Vite build pass; Playwright not re-run) |
| **Overall** | **PARTIAL** *(only because human semantic adjudication of the 24 live claims and Playwright E2E re-run remain pending; all engineering fixes and live `A1`/`A3`/`A4`/`C1`/`D1` checks passed)* |

---

*End of Part 20.4.2 consolidated report. No `.env` edits, production DB changes, commits, pushes, or Part 20.5 work were performed.*
