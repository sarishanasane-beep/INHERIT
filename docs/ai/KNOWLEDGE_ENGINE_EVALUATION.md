# INHERIT — Knowledge Engine Evaluation (Workstream I)

## 1. Evidence & Epistemic Controls
- **Two-Pass Pipeline:** AI candidate extraction resets `validation_status` to `unresolved` before deterministic `span_validator` verification (`backend/app/services/knowledge_service.py`).
- **Distinction Preserved:** `semantic_support_assessed=False` on all deterministic substring matches; `DerivedClaim`s enforce `origin="ai_generated_interpretation"` and cannot be marked `verified_against_source`.
- **Contradictions & Corrections:** Conflicting claims remain preserved as `contradicted`; human corrections create a new superseding `KnowledgeFact` (`review_status="human_reviewed"`) and set `superseded_by_id` without deleting historical records.

## 2. Synthetic Retrieval & Abstention Evaluation Results
Evaluated via `test_knowledge_retrieval_benchmark_and_abstention`, `test_full_mvp_knowledge_and_handover_journey`, and `scripts/phase0_spike.py`:

| Evaluation Scenario | Expected Outcome | Measured Result |
|---|---|---|
| Relevant project query (`"How does HMAC ingress work?"`) | Retrieve P1 source | **1/1 relevant hit** (`s_hmac.id`) |
| Cross-project query (`"stripe_webhook_worker billing"` inside P1) | 0 hits (isolated) | **0/0 leaked hits** |
| Irrelevant / unanswerable query (`"What is the lunch menu?"`, `"What is the secret chocolate recipe?"`) | 0 hits + Assistant abstention | **0 hits; explicit abstention returned** |
| Seeded Phase 0 fixture (10 sources, 6 claims, 1 derived, 4 negative probes) | 4 valid, 2 contradicted, 1 derived, 4/4 negative blocked | **100% matched (`phase0_spike.py` exit 0)** |

**Embedding Decision:** Keyword/word-boundary retrieval (with stopword filtering fixed during hardening) achieved 100% precision and abstention on the synthetic benchmark. Per ADR-002, vector embeddings (`pgvector`) remain deferred until real-team beta queries demonstrate semantic recall gaps.

## 3. Prompt 13 — 12-Category Deterministic Known-Answer Benchmark
Executed via `backend/app/ai/evaluation.py::run_known_answer_benchmark` and `backend/tests/test_knowledge_benchmark.py` (`total_cases=12`, `passed_cases=12`, `semantic_support_proven=False`):

| # | Category | Measured | Verification Notes |
|---|---|---|---|
| 1 | `directly_supported_facts` | 1 / 1 | Verbatim span matched in project source (`semantic_support_assessed=False`). |
| 2 | `missing_evidence` | 1 / 1 | Empty `source_ids` and `supporting_text` stay `unresolved`. |
| 3 | `contradictory_statements` | 1 / 1 | Both conflicting sides preserved without auto-resolution. |
| 4 | `superseded_information` | 1 / 1 | `superseded` facts excluded from default keyword retrieval. |
| 5 | `duplicate_information` | 1 / 1 | Re-running extraction skips already persisted claims. |
| 6 | `ambiguous_short_span` | 1 / 1 | Under-12-char quotation stays `unresolved`. |
| 7 | `incorrect_source_ids` | 1 / 1 | Missing source ID rejected. |
| 8 | `incorrect_supporting_spans` | 1 / 1 | Non-verbatim quote rejected/unresolved. |
| 9 | `cross_project_source_reference` | 1 / 1 | Cross-project citation strictly rejected. |
| 10 | `prompt_injection_and_interpretation_boundary` | 1 / 1 | Embedded injection ignored; `DerivedClaim` remains `ai_generated_interpretation` / `unresolved`. |
| 11 | `unanswerable_abstention` | 1 / 1 | Assistant returns 0 citations and explicit `"Insufficient evidence"` message. |
| 12 | `malformed_provider_response` | 1 / 1 | Malformed provider response raises safe fail-closed error. |

## 4. Prompt 14 — 24-Category Synthetic Assistant & Intelligence Benchmark
Executed via `backend/app/ai/evaluation.py::run_assistant_evaluation_benchmark` and `backend/tests/test_assistant_intelligence.py` using `MockAIProvider` (`total_cases=24`, `passed_cases=24`, `synthetic=True`, `semantic_support_proven=False`):

- `retrieval_precision`: `1.0`
- `relevant_evidence_recall`: `1.0`
- `citation_validity_rate`: `1.0`
- `abstention_correctness_rate`: `1.0`
- `cross_tenant_leakage_count`: `0`
- `private_data_leakage_count`: `0`
- `contradiction_preservation_rate`: `1.0`
- `invalid_source_exclusion_rate`: `1.0`

**All 24 verified category keys (`1_directly_supported_factual` .. `24_human_reviewed_correction_supersession`):**
1. `1_directly_supported_factual`
2. `2_multi_source_factual`
3. `3_technical_decision_explanation`
4. `4_decision_supersession`
5. `5_contradictory_evidence`
6. `6_missing_evidence`
7. `7_ambiguous_question`
8. `8_unanswerable_question`
9. `9_cross_project_isolation`
10. `10_cross_organization_isolation`
11. `11_private_conversation_isolation`
12. `12_deleted_source_exclusion`
13. `13_quarantined_source_exclusion`
14. `14_tampered_source_exclusion`
15. `15_unsupported_citation_rejection`
16. `16_invalid_chunk_reference_rejection`
17. `17_incorrect_source_version_excluded`
18. `18_prompt_injection_in_document`
19. `19_prompt_injection_in_conversation`
20. `20_malformed_provider_response`
21. `21_provider_timeout`
22. `22_duplicate_request_idempotency`
23. `23_partial_answer_with_uncertainty`
24. `24_human_reviewed_correction_supersession`

> **Notice:** Because this suite runs offline against `MockAIProvider`, it deterministically verifies retrieval filtering, tenant/privacy boundaries, evidence grounding, prompt-injection separation, idempotency, and fail-closed provider handling, while live LLM semantic quality remains pending real BharatCode API terms and evaluation.

## 5. Prompt 15 — 20-Category GitHub Contribution Intelligence Benchmark
Executed via `backend/app/ai/evaluation.py::run_github_contribution_evaluation_benchmark` and `backend/tests/test_github_contribution_intelligence.py` using mocked `httpx.MockTransport` GitHub REST responses and `MockAIProvider` (`total_cases=20`, `passed_cases=20`, `synthetic=True`, `semantic_support_proven=False`):

- `parsing_accuracy`: `1.0`
- `classification_accuracy`: `1.0`
- `linking_suggestion_precision`: `1.0`
- `provenance_validity_rate`: `1.0`
- `duplicate_sync_prevented`: `true`
- `cross_tenant_leakage_count`: `0`
- `codemap_edge_validity_rate`: `1.0`
- `assistant_citation_validity_rate`: `1.0`
- `abstention_correctness_rate`: `1.0`

See [GITHUB_INTELLIGENCE_EVALUATION.md](GITHUB_INTELLIGENCE_EVALUATION.md) for the complete 20-case breakdown, metrics, and synthetic limitations.

## 6. Prompt 16 — 25-Category Member Cards, Handover & Onboarding Benchmark
Executed via `backend/app/ai/evaluation.py::run_handover_onboarding_evaluation_benchmark` and `backend/tests/test_prompt16_handover_onboarding.py` using synthetic project fixtures, real FastAPI `TestClient` routes, and `MockAIProvider` (`total_cases=25`, `passed_cases=25`, `synthetic=True`, `semantic_support_proven=False`):

- `citation_validity_rate`: `1.0`
- `source_authorization_correctness`: `1.0`
- `unsupported_claim_rate`: `0.0`
- `abstention_correctness_rate`: `1.0`
- `contradiction_preservation_rate`: `1.0`
- `handover_completeness_rate`: `1.0`
- `task_disposition_correctness`: `1.0`
- `cross_tenant_leakage_count`: `0`
- `private_data_leakage_count`: `0`
- `approval_version_integrity`: `true`
- `access_expiry_correctness`: `true`

See [HANDOVER_ONBOARDING_EVALUATION.md](HANDOVER_ONBOARDING_EVALUATION.md) for the complete 25-case breakdown and synthetic evaluation caveats.
