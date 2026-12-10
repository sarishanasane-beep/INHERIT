# INHERIT — AI Evaluation Log

- **Phase 0 Baseline:** Evaluated deterministically via [PHASE0_EXIT_BENCHMARK.md](PHASE0_EXIT_BENCHMARK.md).
- **Live Model Evaluation:** Pending external verification of BharatCode API endpoints, structured-output behavior, latency, token pricing, and commercial licensing terms.
- **Deterministic Guardrails Verified:** 16/16 automated tests verifying span presence, cross-project rejection, derived-claim uncertainty, contradiction preservation, prompt-injection isolation, and abstention on unanswerable questions (`Q-012`).
- **Prompt 14 Assistant Benchmark (`run_assistant_evaluation_benchmark`):** `24/24` synthetic benchmark cases passed under `MockAIProvider` (`retrieval_precision=1.0`, `relevant_evidence_recall=1.0`, `citation_validity_rate=1.0`, `abstention_correctness_rate=1.0`, `cross_tenant_leakage_count=0`, `private_data_leakage_count=0`, `contradiction_preservation_rate=1.0`, `invalid_source_exclusion_rate=1.0`, `synthetic=true`, `semantic_support_proven=false`). See [KNOWLEDGE_ENGINE_EVALUATION.md](KNOWLEDGE_ENGINE_EVALUATION.md) for category details.
