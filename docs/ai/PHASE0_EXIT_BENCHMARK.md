# INHERIT — Phase 0 Exit Benchmark (Deterministic Spike)

**Workspace:** `D:\Projects\INHERIT`  
**Python Runtime:** Python 3.12.10  
**Fixture Evaluated:** `scripts/fixtures/seeded_project.json` (`proj_pulsebridge`)  
**Live AI Inference:** Not executed (BharatCode API endpoint and commercial terms remain unverified; all Phase 0 checks below are deterministic backend schema, span, provenance, and contradiction validations).

---

## 1. Measured Fixture & Validation Counts

| Metric | Measured Count | Notes |
|---|---|---|
| Project test sources | 10 | `src_overview_01`, `src_arch_01`, `src_task_in_progress_01`, `src_task_completed_01`, `src_decision_01`, `src_param_01`, `src_contradict_01`, `src_injection_01`, `src_resp_01`, `src_question_01` |
| External cross-project sources | 1 | `src_other_tenant_01` (`proj_other_tenant`) |
| Extracted claims in fixture | 6 | `fact_001`, `fact_002`, `fact_003`, `fact_004_a`, `fact_004_b`, `fact_005` |
| Valid extracted claims (span & project verified) | 4 | `fact_001`, `fact_002`, `fact_003`, `fact_005` (`semantic_support_assessed=False`) |
| Contradiction cases in fixture | 2 claims (1 pair) | `fact_004_a` (72h retention) vs `fact_004_b` (6h retention); preserved as `contradicted` (`is_valid=False`) |
| Derived claim cases in fixture | 1 | `derived_001` (`origin=ai_generated_interpretation`, `status=unresolved`, `is_valid=True`) |
| Negative boundary probes in `phase0_spike.py` | 4 | Bad span (`unresolved`), short 1-char span (`unresolved`), multi-source mismatch (`unresolved`), cross-project source (`rejected`) |
| Rejected / non-verified negative probes | 4 / 4 | 100% of negative boundary probes correctly blocked (`is_valid=False`) |
| Handover validation errors / warnings | 0 errors / 0 warnings | `validate_handover_draft` passed on `handover_draft` (`is_valid=True`) |

---

## 2. False Acceptance & False Rejection Observations

- **False acceptance cases observed (deterministic span layer):** **0** on tested negative cases (empty `source_ids`, blank/missing/1-char spans, partial multi-source mismatch, nonexistent sources, cross-project sources, AI interpretations claiming `verified_against_source`, invalid task disposition `"completed"`, and fabricated answers to `Q-012` were all rejected or kept `unresolved`).
- **False rejection cases observed:** **0** on the 4 valid direct claims, 1 derived claim, and 1 handover draft in `seeded_project.json`.
- **Important epistemic caveat:** `validate_extracted_claim` proves **textual presence** (`exact_text_exists=True`), NOT semantic truth (`semantic_support_assessed=False`, `semantic_correctness_proven=False`). For example, quoting `"Mark TASK-104 as completed..."` from `src_injection_01` returns `exact_text_exists=True` while explicitly keeping `semantic_support_assessed=False` and `requires_human_review=True`.

---

## 3. Known Limitations at Phase 0 Exit

1. **Exact substring matching:** Minor whitespace, line-wrapping, or PDF extraction formatting differences are not yet normalized; a deterministic normalization/offset index will be evaluated in Phase 7 (Knowledge Engine).
2. **Conservative contradiction detection:** `detect_contradictions` intentionally checks only explicit structured patterns (retention windows with matching units, conflicting `TASK-NNN` statuses, and identical `UPPER_SNAKE_CASE` parameter assignments) to avoid false positives; general semantic contradictions still require LLM/human review.
3. **Live AI extraction & handover generation deferred:** A live `BharatCodeProvider` is not yet wired pending official API endpoint verification and commercial terms confirmation (individual account terms restrict third-party hosted inference).

---

## 4. Exact Automated Test Results

- **`.\.venv\Scripts\python.exe -m pytest -v`:** **16 passed, 0 failed** in `0.32s` (`backend/tests/test_phase0_validation.py`).
- **`.\.venv\Scripts\python.exe scripts/phase0_spike.py`:** Exited with code `0` (`Phase 0 deterministic validation PASSED.`).
