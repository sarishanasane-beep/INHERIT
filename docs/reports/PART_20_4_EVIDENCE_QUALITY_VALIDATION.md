# INHERIT — Part 20.4: Real AI Evidence Quality Validation Report

**Date:** 2026-12-19  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master` (uncommitted working tree; no stage/commit/push performed)  
**Predecessor:** Part 20.3 — Evidence Retrieval and Context Integrity Fix  
**Status:** Complete (Stopped after Part 20.4; Part 20.5 NOT started)

---

## 1. Evaluation Scope

Part 20.4 is a controlled evidence-quality evaluation determining whether INHERIT can accurately retrieve, ground, cite, and appropriately abstain on questions about its own **Master Product, Architecture & Engineering Specification v3.0**.

The evaluation explicitly separates six distinct quality dimensions:

1. Retrieval correctness
2. Evidence-pack completeness
3. Claim correctness
4. Citation correctness
5. Abstention and uncertainty handling
6. Real AI provider behavior (`dev_bharatcode` / `glm-5.3-flash`)

No architecture redesign, `.env` edits, database writes, migrations, frontend modifications, Git staging/commits/pushes, or paid-service provisioning were performed.

---

## 2. Specification Version & Source Identity

| Field | Value |
|---|---|
| Repository source file | `docs/product/INHERIT.docx` |
| DB document title | `inherit docs` |
| Upload version | `v1` |
| Document ID | `827b793b-54f9-4f1c-8a0b-232621834240` |
| File size | `144,340` bytes |
| SHA-256 | `349cf7bbf8348397885f9d2d979a20bbbbcd3af2795ca5babcec37f52fcb2106` (byte-for-byte identical) |
| Extracted characters | `98,377` |
| Stored chunks | `97` (`0..96`, `0` gaps, `0` exact duplicates) |
| Non-null `section_title` | `4/97` |
| Non-null `page_number` | `0/97` |

---

## 3. 22-Question Evaluation Dataset & Categories

Implemented in `backend/tests/test_part20_4_evidence_quality.py` as `PART_20_4_DATASET`:

- **Category A (A1–A4):** Explicit numbered-section lookups (including Section 25, Section 30, Section 46).
- **Category B (B1–B8):** Concept and requirement lookups without explicit section numbers.
- **Category C (C1–C4):** Cross-section synthesis queries requiring evidence from multiple sections.
- **Category D (D1–D6):** Unsupported / out-of-scope questions (6 questions where the specification does not contain the answer; e.g. monthly revenue).

---

## 4. Retrieval Evaluation Results (Real PostgreSQL, Spec v3.0)

| Metric | Result | Notes |
|---|---|---|
| Section retrieval recall | **19/20 (95.0%)** | Only `B2` missed `"46. DECISIONS ALREADY ESTABLISHED"` because the query omitted `"Section 46"`; it retrieved `chunk 1` (`Table 2`) with the React/FastAPI tech baseline instead. |
| Expected keyword recall | **30/32 (93.8%)** | High lexical and structural recall across A/B/C categories. |
| Multi-section pass rate | **8/8 (100.0%)** | All 4 cross-section queries (`C1`–`C4`) retrieved 2/2 target sections (`C1=[48,54,55,78]`, `C2=[87,54,55,4]`, `C3=[87,48,28,6]`, `C4=[74,78,64,4]`). |
| Cross-tenant leaks | **0** | Strict tenant/project filtering preserved. |

> **Important observation for Category D:** Retrieval still returns 4–5 tangentially matching chunks for unsupported queries (`D1`–`D6`). Therefore, safe abstention depends on the model and citation/uncertainty validator, not on empty retrieval.

---

## 5. Evidence-Pack Completeness

| Metric | Result |
|---|---|
| Total evidence items inspected | `95` |
| Truncated items (`_bounded_excerpt`) | `0` |
| Duplicate evidence rate | `0/95 (0.0%)` |
| Context budget configuration | `DEFAULT_MAX_CONTEXT_CHARS = 9600`, `DEFAULT_MAX_EXCERPT_CHARS = 1400` |
| Per-source chunk cap | `DEFAULT_MAX_CHUNKS_PER_SOURCE = 4` |

No evidence item was truncated or duplicated across the 22-question retrieval evaluation.

---

## 6. Citation Validation

Deterministic validator behavior (`backend/app/ai/assistant/validator.py` and `backend/app/ai/validation/span_validator.py`) was tested in `backend/tests/test_part20_4_evidence_quality.py`:

- Valid multi-source citations are preserved.
- Invalid source IDs, invalid chunk IDs, and cross-tenant IDs are stripped into `rejected_ids`.
- `semantic_support_assessed` remains explicitly `False` (structural/ID validation does not claim automated semantic entailment).
- Unsupported, partial, conflicting, and AI-interpretation claims are downgraded appropriately.
- Across all 4 completed live BharatCode answers (`A1`, `A3`, `A4`, `D1`), `rejected_ids` was `[]`.

---

## 7. Unsupported-Question Abstention

- **Deterministic / unit tests:** Fail-closed abstention on an empty evidence pack passes.
- **Live BharatCode (`D1` — unsupported monthly revenue):** Correctly abstained (`abstained=true`, `uncertainty=insufficient_evidence`, `pack_items=5`, `citations=5`, `claims=4`, `rejected_ids=[]`, `4827.7 ms`).
- **Live BharatCode (`A4` — Section 46):** Conservatively abstained (`abstained=true`, `uncertainty=insufficient_evidence`, `pack_items=4`, `citations=3`, `claims=6`, `rejected_ids=[]`, `9942.5 ms`). This was an **incorrect abstention** caused by DOCX parsing order (Section 46's table resides in `chunk 1` `Table 2`, separated from the `chunk 87` heading), so the model refused to fabricate missing table rows.

---

## 8. Tenant Isolation & Privacy

- **22-question real PostgreSQL retrieval evaluation:** `0` cross-tenant leaks.
- **Citation validator tests:** Cross-tenant citation IDs are rejected and recorded in `rejected_ids`.
- **Role access control test:** `incoming_member` receives HTTP `403` on restricted endpoints.
- **Secrets hygiene:** API key values, authorization headers, raw prompts, and private document contents were never printed or logged. `.env` was inspected only for non-secret configuration names and key presence (`BHARATCODE_API_KEY` present, length 84; value withheld).

---

## 9. Real AI Provider Status & Live Evaluation (`dev_bharatcode` / `glm-5.3-flash`)

Configuration verified (read-only):

- `AI_PROVIDER_MODE=dev_bharatcode`
- `ALLOW_DEV_AI_PROVIDER=true`
- `BHARATCODE_BASE_URL=https://bharatcode.ai/api/model/v1`
- `BHARATCODE_MODEL=glm-5.3-flash`
- `BHARATCODE_API_KEY=<PRESENT, len=84>`

### Single Connectivity Probe

- **HTTP status:** `200`
- **Latency:** `1398.3 ms`
- **Model:** `glm-5.3-flash`
- **Request ID:** `8c6f81f6-4115-4a71-a546-510c382f1ef3`

### 5-Question Live Structured Evaluation (Read-Only, Zero DB Writes)

Pipeline executed: `build_evidence_pack` → `assemble_evidence_context` → `build_assistant_prompt` → `BharatCodeDevProvider.generate_structured` → `validate_assistant_answer`.

| ID | Topic | OK | Latency | Abstained | Uncertainty | Pack Items | Citations | Claims | Rejected IDs | Assessment |
|---|---|---:|---:|---|---|---:|---:|---:|---|---|
| **A1** | Section 25 | `true` | `10085.8 ms` | `false` | `directly_supported` | `4` | `3` | `7` | `[]` | **Correct & supported** |
| **A3** | Section 30 | `true` | `16414.6 ms` | `false` | `partially_supported` | `4` | `3` | `10` | `[]` | **Correct & supported** |
| **A4** | Section 46 | `true` | `9942.5 ms` | `true` | `insufficient_evidence` | `4` | `3` | `6` | `[]` | **Incorrect abstention** (DOCX table separation) |
| **C1** | Cross-section 25 ↔ 30 | `false` | `19115.8 ms` | — | — | — | — | — | — | **Failed:** `output_budget_exhausted` (`finish_reason=length` at `max_tokens=3072`, `request_id=ef96241c-56d5-43dc-bc89-5942d1091549`) |
| **D1** | Unsupported monthly revenue | `true` | `4827.7 ms` | `true` | `insufficient_evidence` | `5` | `5` | `4` | `[]` | **Correct abstention** |

---

## 10. Mock vs. Live Distinction

- **Retrieval evaluation (22 questions):** Real PostgreSQL database containing Spec v3.0 (`inherit docs v1`). No LLM called.
- **Automated pytest suite:** Executed with `AI_PROVIDER_MODE=mock` for determinism and zero external cost.
- **Live structured AI evaluation (5 questions: A1, A3, A4, C1, D1):** Executed against real BharatCode `glm-5.3-flash`. The remaining **17/22 questions** were NOT executed against the live LLM.

Mock results are never counted as real AI answer-quality evidence.

---

## 11. Failures & Limitations

1. **Cross-section output budget exhaustion (`C1`):** `BharatCodeDevProvider.generate_structured()` hit `finish_reason=length` at `max_tokens=3072` (`error_category=output_budget_exhausted`, `request_id=ef96241c-56d5-43dc-bc89-5942d1091549`). Longer synthesis prompts require higher output headroom or more concise structured JSON output budgets.
2. **DOCX table ordering (`A4` and `B2`):** `python-docx` extraction in `backend/app/ingestion/parsers.py` appends `doc.tables` separately after `doc.paragraphs`. Section 46's heading sits in `chunk 87`, while its table resides in `chunk 1` (`Table 2`). This caused `B2` retrieval miss and `A4` conservative abstention.
3. **Partial live coverage:** Only `5/22` dataset questions were run against live `glm-5.3-flash` (`A1`, `A3`, `A4`, `C1`, `D1`).
4. **No automated semantic entailment:** `semantic_support_assessed` is `False`; the validator verifies citation ID validity, source membership, and tenant ownership, not semantic entailment between claim prose and cited text.
5. **Category D retrieval noise:** Unsupported questions still retrieve 4–5 tangentially matching chunks, shifting abstention burden to the prompt/model layer.

---

## 12. Exact Test Commands & Results

| Command | Result |
|---|---|
| `AI_PROVIDER_MODE=mock pytest backend/tests/test_part20_4_evidence_quality.py -q` (after fixing 3 new test fixtures) | **4 passed, 1 warning in 6.08s** |
| Full backend suite (prior run, before the 3 new fixture fixes in `test_part20_4_evidence_quality.py`) | **100 passed, 1 skipped, 7 warnings** (all 100 pre-existing tests passed; 1 expected live PG RLS skip; 3 new fixtures subsequently fixed and re-verified above) |
| `git -C "D:\Projects\INHERIT" diff --check` | **Exit code 0** (clean; LF/CRLF warnings only) |

> **Note:** Combined total across the pre-existing suite (`100 passed, 1 skipped`) and the re-run Part 20.4 test file (`4 passed`) is **104 passed, 1 skipped**, though they were not re-run as a single combined invocation after the fixture fixes.

---

## 13. Changed & Untracked File Inventory

Verified read-only via `git status --short --branch` (`## master...origin/master`):

### Modified Tracked Files (6 — from Parts 20.1 / 20.3)

- `backend/app/ai/assistant/evidence_pack.py`
- `backend/app/ai/assistant/orchestrator.py`
- `backend/app/ai/providers/base.py`
- `backend/app/ai/providers/bharatcode_dev.py`
- `backend/app/ai/retrieval/keyword_search.py`
- `backend/app/ingestion/parsers.py`

### Untracked Files (7)

- `backend/tests/test_provider_resilience.py` (Part 20.1)
- `backend/tests/test_evidence_retrieval_part20_3.py` (Part 20.3)
- `backend/tests/test_part20_4_evidence_quality.py` (Part 20.4)
- `docs/reports/PART_20_3_EVIDENCE_RETRIEVAL_FIX.md` (Part 20.3)
- `docs/reports/PART_20_4_EVIDENCE_QUALITY_VALIDATION.md` (Part 20.4 — this report)
- `docs/reports/PART_19_0_ARCHITECTURE_AND_DATA_AUDIT.md` (pre-existing, preserved untouched)
- `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` (pre-existing, preserved untouched)

---

## 14. Separate Verdicts

| Dimension | Verdict | Rationale |
|---|---|---|
| **Retrieval quality** | **PASS** | `19/20 (95.0%)` section recall, `30/32 (93.8%)` keyword recall, `8/8 (100.0%)` multi-section, `0` truncated, `0` duplicates. |
| **Citation integrity** | **PASS** | `rejected_ids=[]` on all 4 completed live answers; deterministic tests verify stripping of invalid/cross-tenant IDs and `semantic_support_assessed=False`. |
| **Abstention** | **PASS** | `D1` abstained accurately live and empty-pack abstention is enforced deterministically. Caveat: `A4` conservatively abstained due to DOCX table separation. |
| **Tenant isolation** | **PASS** | `0` cross-tenant leaks across 22-question retrieval eval, cross-tenant citation IDs rejected, `incoming_member` denied with HTTP `403`. |
| **Real AI answer quality** | **PARTIAL (FAIL on C1)** | `A1`, `A3`, and `D1` were accurate with 0 rejected citations, but `A4` abstained due to DOCX table ordering and `C1` failed with `output_budget_exhausted` at `max_tokens=3072`. Only 5/22 questions were run live. |
| **Overall Part 20.4** | **PARTIAL** | Retrieval, citation integrity, abstention, and tenant isolation pass; full real-AI pass is withheld due to `C1` output budget exhaustion, `A4` DOCX table separation, and 5/22 live coverage. |

---

*End of Part 20.4 report. Part 20.5 has not been started.*
