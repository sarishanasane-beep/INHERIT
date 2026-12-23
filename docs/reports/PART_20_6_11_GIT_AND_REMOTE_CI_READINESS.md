# INHERIT — Part 20.6.11: Final Git & Remote CI Readiness

**Date:** 2026-12-20  
**Branch:** `master...origin/master` | **HEAD:** `6afdf4e` (`feat(intelligence): complete proactive project intelligence engine`)  
**Remote CI Status:** **PENDING** *(Parts 20.1–20.6 changes are local and uncommitted; remote CI has NOT run on them yet)*

## Hygiene Verification
- `git diff --check`: **exit `0`** (LF/CRLF notices only)
- Secret scan (`git diff`): **`0` hits**
- `.env`: **Not modified / not tracked**
- Database dumps / credentials / user data: **None in repository**

## Proposed Commit Plan (Requires Developer Authorization — NOT Executed)
1. **Commit 1 — Provider resilience & structured output:** `backend/app/ai/providers/base.py`, `backend/app/ai/providers/bharatcode_dev.py`, `backend/app/ai/assistant/orchestrator.py`, `backend/app/ai/prompts/templates.py`, `backend/tests/test_provider_resilience.py`
2. **Commit 2 — Retrieval, DOCX XML-order parsing & citation-eval layer:** `backend/app/ai/retrieval/keyword_search.py`, `backend/app/ai/assistant/evidence_pack.py`, `backend/app/ingestion/parsers.py`, `backend/app/ai/assistant/citation_eval.py`, `backend/tests/test_evidence_retrieval_part20_3.py`, `backend/tests/test_part20_4_evidence_quality.py`, `backend/tests/test_part20_4_1_remediation.py`
3. **Commit 3 — Part 20 engineering reports:** `docs/reports/PART_20_*.md` *(preserve pre-existing `PART_19_0_*` and `PROMPT_12_11_*` separately unless explicitly authorized)*

## Remote CI Execution Plan (After Approved Push)
1. `backend-and-rls`: PostgreSQL 16, `INHERIT_REQUIRE_PG_RLS=1`, `NOBYPASSRLS` role, Alembic head `20261218_0012`, full pytest.
2. `frontend`: `npm ci`, `npm test`, `npm run build`.
3. `playwright-e2e`: Chromium E2E across all 17 tests.
