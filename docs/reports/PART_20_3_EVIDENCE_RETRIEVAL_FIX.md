# INHERIT Part 20.3 — Evidence Retrieval and Context Integrity Fix

**Status:** Complete & Locally Verified (Uncommitted; not staged or pushed)  
**Branch:** `master`  
**Scope:** Retrieval ranking, multi-chunk survival, excerpt integrity, DOCX heading propagation, and bounded structured output budget.

---

## 1. Root Causes Fixed
1. **One-chunk-per-source bottleneck (`keyword_search.py`):** `collect_project_evidence_candidates()` previously kept only a single `best_chunk` per `SourceRecordModel` **and** deduplicated final hits by `(record_type, record_id)` without `chunk_id`. As a result, at most 1 of 97 chunks from `inherit docs (v1)` could enter any `EvidencePack`.
2. **Flat binary token scoring (`keyword_search.py`):** `_score_text()` counted only distinct query tokens with no heading boost, exact section-number matching, or consecutive phrase weighting.
3. **Hard `[:900]` excerpt truncation (`evidence_pack.py`):** Full `1,150–1,200`-char chunks were sliced at `900` chars, cutting off Sections 25, 30, and 46 headings/bodies located near chunk boundaries.
4. **Missing numbered DOCX heading propagation (`parsers.py`):** Only styled `Heading` paragraphs set `current_section`; plain-formatted numbered headings like `25. AI FEASIBILITY SPIKE` left `section_title = null`.
5. **Tight structured output default (`bharatcode_dev.py`):** `generate_structured()` defaulted `max_tokens` to `2048`, risking `finish_reason == "length"` (`output_budget_exhausted`) on verbose structured JSON answers.

## 2. Files Changed
- `backend/app/ai/retrieval/keyword_search.py`: Added `DEFAULT_MAX_CHUNKS_PER_SOURCE = 4`, `_score_chunk()` (token overlap + heading boost + `section N` match boost + consecutive phrase boost), `_is_near_duplicate_chunk()` (Jaccard >= 0.90), adjacent continuation chunk inclusion for explicit section queries, and `(record_type, record_id, chunk_id)` deduplication/deterministic ordering.
- `backend/app/ai/assistant/evidence_pack.py`: Raised `DEFAULT_MAX_CONTEXT_CHARS` (`6000` -> `9600`), added `DEFAULT_MAX_EXCERPT_CHARS = 1400`, added `_bounded_excerpt()` (preserves full chunks when `<= 1400` chars; preserves head + tail with `[... excerpt truncated ...]` marker otherwise), and passed `raw_query=active_plan.raw_query`.
- `backend/app/ingestion/parsers.py`: Added `_is_numbered_section_heading()` recognizing standalone numbered ALL CAPS / Title Case headings without matching ordinary numbered list sentences.
- `backend/app/ai/providers/bharatcode_dev.py`: Adjusted `generate_structured()` default `max_tokens` to `min(request.max_tokens or 3072, 4096)` without changing General AI defaults.
- `backend/tests/test_evidence_retrieval_part20_3.py`: New regression suite covering Sections 25, 30, and 46, multi-chunk survival, truncation integrity, prompt-injection stripping, cross-tenant isolation, and DOCX numbered heading detection.
- `backend/tests/test_provider_resilience.py`: Hardened log assertion under full-suite logging handler configuration.

## 3. Retrieval Behaviour — Before vs. After (Real `inherit docs` Spec v3.0 in PostgreSQL)

| Question | Before (Part 20.2) | After (Part 20.3) |
|---|---|---|
| **Section 25 (AI Feasibility Spike)** | 1 chunk (`48`, truncated to `900` chars); `49` & `78` dropped | **4 full chunks** (`48` [score 20, `1180` chars, `25=True`], `78` [score 11, `1193` chars], `49` [score 3, `1163` chars, continuation], `45` [score 2, `1169` chars]), `4,705` chars total |
| **Section 30 (Architectural Approach)** | 1 chunk (`54`, truncated to `900` chars); `55` dropped | **4 full doc chunks + metadata** (`54` [score 13, `1149` chars, `30=True`], `55` [score 13, `1189` chars, `30=True`], `57` [score 5, `1196` chars], `87` [score 5, `1178` chars, `46=True`]), `4,780` chars total |
| **Section 46 (Decisions Already Established)** | 1 chunk (`87`, truncated to `900` chars) | **4 full chunks** (`87` [score 19, `1178` chars, `46=True`], `79` [score 8, `1092` chars], `5` [score 4, `1143` chars], `4` [score 4, `1172` chars]), `4,585` chars total |

## 4. Safe Metadata Backfill Procedure for Existing Records
Existing uploaded records were **not** modified automatically. To populate `section_title` on existing `inherit docs (v1)` chunks in the future, re-upload the document as a new version (or run an approved offline re-parse job targeting only `document_id = 827b793b-54f9-4f1c-8a0b-232621834240`).

## 5. Verification Results
- **Full Backend Pytest (`AI_PROVIDER_MODE=mock pytest -q`):** **99 passed, 1 skipped, 7 warnings** (205.16s). The single skipped test is the live PostgreSQL `NOBYPASSRLS` test (expected locally when `INHERIT_REQUIRE_PG_RLS` is unset; executed in GitHub Actions CI).
- **Targeted Retrieval & Provider Resilience Suites:** Included in the full `99 passed` run — `test_evidence_retrieval_part20_3.py` (3/3 passed: Sections 25/30/46, multi-chunk survival, bounded head/tail truncation, DOCX heading detection, cross-tenant isolation) and `test_provider_resilience.py` (5/5 passed: 503 `model_unavailable`, 401/403, 429, timeout, invalid JSON, sanitized logging, General AI & Project Intelligence turns).
- **Live PostgreSQL Read-Only Retrieval Check:** Confirmed Sections 25, 30, and 46 all return full multi-chunk evidence intact.
- **Patch Hygiene (`git diff --check` & Secret Scan):** **PASS** (exit code 0; no `.env` changes, no secrets/keys in diff, no frontend or migration modifications).
- **Frontend / TypeScript / Build / Playwright:** Not affected (no frontend or API contract changes); not re-run.

## 6. Remaining Limitations
- No vector/semantic embedding index is configured; retrieval remains deterministic keyword + heading + phrase + section-number matching.
- Existing `inherit docs (v1)` chunks still have `section_title = null` on 93/97 body chunks until re-ingested.
- Live BharatCode inference was not invoked during Part 20.3 per instructions.
