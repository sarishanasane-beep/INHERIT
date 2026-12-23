# INHERIT — Part 20.4.1: Evidence Quality Remediation & Final Regression Report

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master` (uncommitted working tree; no stage/commit/push performed)  
**Predecessor:** Part 20.4 — Real AI Evidence Quality Validation (`PARTIAL`)  
**Status:** Complete (Stopped after Part 20.4.1; Part 20.5 NOT started)

---

## 1. Root Cause of A4 (DOCX Table Evidence Separation)

Inspection of `backend/app/ingestion/parsers.py` (`parse_docx_bytes`) and direct XML body inspection of `docs/product/INHERIT.docx` (`2800` paragraphs, `3` tables) confirmed a structural extraction bug:

- **Previous behavior:** `parse_docx_bytes()` iterated all `doc.paragraphs` first and only afterwards iterated all `doc.tables`, appending tables at the end of the document tagged with the final `current_section` instead of their owning section.
- **Actual XML order in `docs/product/INHERIT.docx`:**
  - `Table 1` (`10` rows: `Capability | Project Owner | ...`) appears before any numbered section heading.
  - `Table 2` (`18` rows: `Decision | Baseline`) sits directly inside **`46. DECISIONS ALREADY ESTABLISHED`**.
  - `Table 3` (`22` rows: `Term | Meaning`) sits inside **`50. WHAT INHERIT SHOULD BECOME`**.
- **Consequence:** Table 2 was separated from the Section 46 heading (`chunk 87`) and landed in `chunk 1` (`Table 2`), causing the `B2` retrieval miss and `A4` conservative abstention during live Part 20.4 evaluation.

---

## 2. Root Cause of C1 (Structured Output Budget Exhaustion)

Inspection of `backend/app/ai/prompts/templates.py`, `backend/app/ai/assistant/schemas.py`, and `backend/app/ai/providers/bharatcode_dev.py` showed:

- **No blind `max_tokens` bug:** `BharatCodeDevProvider.generate_structured()` sets `max_tokens = min(request.max_tokens or 3072, 4096)` and correctly detects `finish_reason == "length"` as `AIProviderError(error_category="output_budget_exhausted")`.
- **Prompt/schema verbosity:** `build_assistant_prompt()` (`v2.1-assistant`) did not bound answer length, did not cap the number of `claims` or `follow_up_questions`, and asked the model to emit server-populated boilerplate keys (`"citation_record_ids": []`, `"semantic_support_assessed": false`) on every single claim. On cross-section synthesis queries like `C1` (Section 25 ↔ Section 30), the model could exceed `3072` output tokens before closing the JSON object.

---

## 3. Changes Made

### A4 — True XML Document-Order DOCX Parsing & Header Context
- **File:** `backend/app/ingestion/parsers.py`
  - Walked `doc.element.body.iterchildren()` in true XML order (`w:p` via `DocxParagraph`, `w:tbl` via `DocxTable`).
  - Kept tables inside their owning `current_section` bucket (or standalone `Table {idx}` bucket when appearing before any heading).
  - Emitted `Table {idx} Header: ...` for row 1 and preserved column headers per row as `Table {idx} Row {r}: Header=Value | ...`.
  - Preserved all existing ZIP/XXE security preflights, timeouts, character bounds, and provenance metadata.
  - Verified in memory against `docs/product/INHERIT.docx`: `status=parsed`, `chars=102313`, `segments=229`; Section 46 now directly contains `Table 2 Header: Decision | Baseline`, `Decision=Architecture | Baseline=Modular monolith plus background worker`, and `Decision=Frontend | Baseline=React, TypeScript, Vite, Tailwind`.

### C1 — Prompt & Output-Schema Efficiency (No Blind `max_tokens` Increase)
- **File:** `backend/app/ai/prompts/templates.py`
  - Bumped `ASSISTANT_PROMPT_VERSION` from `"v2.1-assistant"` to `"v2.2-assistant"`.
  - Removed redundant server-populated keys (`citation_record_ids`, `semantic_support_assessed`) from the prompt's JSON template; Pydantic defaults and `validate_assistant_answer()` still populate and enforce them server-side.
  - Added explicit output-budget guidance: target `<= 350` words in `answer`, at most `5` concise single-sentence items in `claims`, and at most `2` concise `follow_up_questions`.
  - Kept `max_tokens` cap unchanged (`min(request.max_tokens or 3072, 4096)`) and preserved `finish_reason == "length"` → `output_budget_exhausted` error detection.

---

## 4. Citation-Support Evaluation Improvements

- **New File:** `backend/app/ai/assistant/citation_eval.py`
  - Added `CitationSupportEvaluationRecord` and `evaluate_claim_citation_support()` to distinguish five epistemic dimensions explicitly:
    1. `citation_identity_valid`: resolves strictly to an authorized `EvidenceItem` in the current org/project.
    2. `source_span_exists`: non-empty source/chunk/record anchor and excerpt.
    3. `exact_quotation_supported`: optional verbatim substring check when a `quoted_span` is supplied (explicitly labeled as NOT semantic entailment).
    4. `semantic_support_status` / `semantic_support_verified`: always `"pending_human_review"` (or `"not_applicable_invalid_citation"` when no valid evidence exists) and `semantic_support_verified: Literal[False] = False`.
    5. Unsupported / overextended detection: flags `"unsupported_no_valid_evidence"` and `"overextended_partial_invalid_evidence"`.
  - Produces a reviewable record containing `claim_text`, `referenced_evidence_ids`, `valid_evidence_ids`, `invalid_evidence_ids`, `expected_support_classification`, `actual_assessment`, and `reason`.

---

## 5. Regression Tests Added

- **New File:** `backend/tests/test_part20_4_1_remediation.py` (6 tests):
  1. `test_a4_docx_table_stays_in_owning_section_with_header_context` — verifies synthetic DOCX table stays inside Section 46 with header context and does not leak into trailing Section 47.
  2. `test_a4_real_inherit_spec_docx_keeps_section_46_table_attached` — verifies real `docs/product/INHERIT.docx` keeps `Table 2` attached to Section 46 (in-memory read only, zero DB writes).
  3. `test_c1_prompt_omits_boilerplate_and_compact_json_validates` — verifies `v2.2-assistant` omits boilerplate keys, caps claims/follow-ups, and compact JSON validates cleanly with server-populated `citation_record_ids` and `semantic_support_assessed=False`.
  4. `test_c1_output_budget_exhausted_detected_for_truncated_and_empty_length_responses` (parametrized: truncated JSON and empty string) — verifies `BharatCodeDevProvider.generate_structured()` raises `AIProviderError(error_category="output_budget_exhausted")` with `request_id` using mocked HTTP (zero live calls).
  5. `test_citation_support_evaluation_distinguishes_identity_span_quote_and_semantics` — verifies exact-quote match still reports `semantic_support_status="pending_human_review"`, missing quote detection, overextended cross-tenant rejection, and unsupported claim detection.

---

## 6. Full Backend Regression Results

Executed in the final working tree with zero live provider calls:

| Command | Result |
|---|---|
| `AI_PROVIDER_MODE=mock .\.venv\Scripts\pytest.exe -q` | **109 passed, 1 skipped, 7 warnings in 205.68s (0:03:25)** (`PYTEST_EXIT=0`) |
| `git diff --check` | **Exit code 0** (`DIFF_CHECK_EXIT=0`, LF/CRLF notices only) |

Included in the single combined 109-pass run:
- All pre-existing backend tests (100 passed, 1 expected live PostgreSQL RLS skip).
- Part 20.3 retrieval regression tests (`test_evidence_retrieval_part20_3.py`).
- Provider resilience tests (`test_provider_resilience.py`).
- All 4 fixed Part 20.4 evaluation tests (`test_part20_4_evidence_quality.py`).
- All 6 new Part 20.4.1 remediation tests (`test_part20_4_1_remediation.py`).

Warnings (7 total, all pre-existing library deprecations):
- 1 × `StarletteDeprecationWarning` (`httpx` with `starlette.testclient`).
- 6 × `alembic` `DeprecationWarning` (`path_separator` not set in Alembic config).

---

## 7. Remaining Limitations

1. **No live provider re-test performed (per Part 20.4.1 boundaries):** Real BharatCode `glm-5.3-flash` behavior on `C1` (with `v2.2-assistant`) and `A4` (after document re-ingestion) has **not** yet been re-verified live.
2. **Existing live DB copy not re-ingested:** Per strict boundaries ("No production database changes"), the existing `inherit docs (v1)` row in PostgreSQL still holds the pre-fix chunks until the user chooses to re-upload/re-parse the document.
3. **Semantic citation verification still pending human review:** `semantic_support_verified` is deterministically `False` (`pending_human_review`) and is **not** claimed as verified.
4. **Live coverage from Part 20.4 remains 5/22 questions:** The remaining 17 questions were verified only through retrieval and deterministic mock tests.

---

## 8. Changed & Untracked File Inventory

Verified read-only via `git status --short --branch` (`## master...origin/master`):

### Modified Tracked Files (7)
- `backend/app/ai/assistant/evidence_pack.py` (Part 20.3)
- `backend/app/ai/assistant/orchestrator.py` (Part 20.1)
- `backend/app/ai/prompts/templates.py` (**Part 20.4.1**)
- `backend/app/ai/providers/base.py` (Part 20.1)
- `backend/app/ai/providers/bharatcode_dev.py` (Part 20.1 / 20.3)
- `backend/app/ai/retrieval/keyword_search.py` (Part 20.3)
- `backend/app/ingestion/parsers.py` (Part 20.3 / **Part 20.4.1**)

### Untracked Files (9 + this report = 10)
- `backend/app/ai/assistant/citation_eval.py` (**Part 20.4.1**)
- `backend/tests/test_part20_4_1_remediation.py` (**Part 20.4.1**)
- `backend/tests/test_part20_4_evidence_quality.py` (Part 20.4)
- `backend/tests/test_evidence_retrieval_part20_3.py` (Part 20.3)
- `backend/tests/test_provider_resilience.py` (Part 20.1)
- `docs/reports/PART_20_4_1_REMEDIATION_REPORT.md` (**Part 20.4.1 — this report**)
- `docs/reports/PART_20_4_EVIDENCE_QUALITY_VALIDATION.md` (Part 20.4)
- `docs/reports/PART_20_3_EVIDENCE_RETRIEVAL_FIX.md` (Part 20.3)
- `docs/reports/PART_19_0_ARCHITECTURE_AND_DATA_AUDIT.md` (pre-existing, preserved untouched)
- `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` (pre-existing, preserved untouched)

---

## 9. Explicit Verdict

| Area | Verdict |
|---|---|
| **A4 DOCX table extraction fix** | **PASS (code & unit/fixture tests)** — verified on synthetic DOCX and in-memory `INHERIT.docx`; DB re-ingestion not executed per boundary |
| **C1 output-budget prompt & error-detection fix** | **PASS (deterministic / mocked)** — live `glm-5.3-flash` re-run not executed per boundary |
| **Citation-support evaluation layer** | **PASS (deterministic identity/span/quote separation)**; **semantic support: PENDING HUMAN REVIEW** |
| **Full backend regression (`AI_PROVIDER_MODE=mock`)** | **PASS** (`109 passed, 1 skipped, 7 warnings`, `git diff --check` exit `0`) |
| **Overall Part 20.4.1** | **PARTIAL** (all targeted code fixes and mock/deterministic regressions pass cleanly; live `C1`/`A4` verification, DB re-ingestion, and human semantic-support review remain pending) |

---

*End of Part 20.4.1 report. No `.env` changes, live provider calls, DB changes, Git staging/commits/pushes, or Part 20.5 work were performed.*
