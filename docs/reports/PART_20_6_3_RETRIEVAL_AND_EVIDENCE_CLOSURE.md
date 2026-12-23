# INHERIT — Part 20.6.3: Retrieval & Evidence Quality Closure

**Date:** 2026-12-20  
**Status:** **CLOSED (with noted qualifier-preservation follow-up)**

- **Multi-chunk per source:** `DEFAULT_MAX_CHUNKS_PER_SOURCE = 4` (`keyword_search.py`).
- **Context & truncation:** `DEFAULT_MAX_CONTEXT_CHARS = 9600`, `DEFAULT_MAX_EXCERPT_CHARS = 1400`, explicit `[... excerpt truncated ...]` marker; `0/95` truncated items in 22-question eval.
- **DOCX XML body order & headings:** `parsers.py` walks `doc.element.body.iterchildren()`; `section_title` populated on `253/256 (98.8%)` chunks; Section 46 heading and `Table 2` co-located in chunk `242`.
- **Recall (22-question Spec v3.0):** `17/20 (85.0%)` strict literal; `19/20 (95.0%)` section-family; `8/8 (100.0%)` multi-section family; `0` dups; `0` cross-tenant leaks.
- **Regression tests:** `test_evidence_retrieval_part20_3.py`, `test_part20_4_evidence_quality.py`, `test_part20_4_1_remediation.py` — all passing inside the `109`-pass suite.
