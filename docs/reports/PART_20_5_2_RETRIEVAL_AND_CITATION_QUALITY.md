# INHERIT — Part 20.5.2: Retrieval and Citation Quality Assessment

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Evaluation Artifacts:** `scratch/part20_4_2_retrieval_eval.json`, `scratch/part20_4_2_live_eval.json`, `scratch/part20_4_4_adjudication_summary.json`

## 1. Status of Previously Identified Weaknesses

| Weakness | Fixed? | Evidence |
|---|---|---|
| One-best-chunk-per-source bottleneck | **Yes** | `DEFAULT_MAX_CHUNKS_PER_SOURCE = 4` in `keyword_search.py` |
| Insufficient evidence candidates | **Yes** | Multi-chunk scoring + adjacent continuation chunk for explicit section queries |
| 900-char excerpt truncation | **Yes** | `DEFAULT_MAX_EXCERPT_CHARS = 1400`, `DEFAULT_MAX_CONTEXT_CHARS = 9600`; `0/95` truncated items |
| Missing DOCX heading propagation | **Yes** | `section_title` populated on `253/256 (98.8%)` chunks (was `4/97`) |
| Flat token-presence scoring | **Yes** | `_score_chunk()` weights token overlap, heading match, `section N`, and phrase boost |
| DOCX table separation (`A4`) | **Yes** | True XML body order in `parsers.py`; Section 46 & `Table 2` co-located in chunk `242` |
| Structured output budget exhaustion (`C1`) | **Yes** | Compact `v2.2-assistant` prompt; `C1` completed in `6733.9 ms` at `max_tokens=3072` |

## 2. Quantitative Metrics (22-Question Spec v3.0 Evaluation)

- **Strict literal section recall:** `17/20 (85.0%)` (effective section-family coverage: **`19/20 = 95.0%`** — `B1`/`C2` retrieved granular `30.1`/`30.2` subsections)
- **Strict literal multi-section (`C1`–`C4`):** `7/8 (87.5%)` (effective section-family: **`8/8 = 100.0%`**)
- **Truncated excerpts:** **`0/95`** | **Duplicates:** **`0/95`** | **Cross-tenant leaks:** **`0`**
- **Warm retrieval latency (PostgreSQL 17.12, 256 chunks):** **`29.9 – 33.9 ms`** (cold: `172.0 ms`)

## 3. Live Citation & Semantic Support Metrics (5 Questions, 24 Claims)

- **Citation identity validity:** **`24/24`** (`0` rejected IDs, `0` cross-tenant)
- **Source-span verbatim DB match:** **`15/15`** unique `SourceChunk` rows + `1` non-chunk metadata record
- **Semantic support (assistant-assisted, `DEVELOPER_CONFIRMATION_REQUIRED`):** **`20` `SUPPORTED`, `4` `PARTIALLY_SUPPORTED`, `0` `UNSUPPORTED`, `0` `INCORRECT_CITATION`**
- **Abstention (`D1`):** **`CORRECT_ABSTENTION`**

## 4. Key Remaining Quality Opportunities
1. Preserve hedging/conditional qualifiers (*"where justified"*, *"if justified"*, *"subject to verification"*, *"not necessary"*) in synthesized answers.
2. Scope negative claims strictly to retrieved evidence (e.g. `D1-C1`).
3. Expand live LLM evaluation coverage beyond `5/22` questions once commercial/higher-quota free provider access is available.
