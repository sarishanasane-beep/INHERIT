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
