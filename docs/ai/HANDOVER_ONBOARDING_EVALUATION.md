# INHERIT Handover, Member Cards & Onboarding Evaluation (Prompt 16)

## 1. Benchmark Overview

- **Runner:** `backend/app/ai/evaluation.py::run_handover_onboarding_evaluation_benchmark`
- **Pytest entry point:** `backend/tests/test_prompt16_handover_onboarding.py::test_prompt16_handover_onboarding_25_case_benchmark`
- **Execution mode:** Deterministic offline evaluation over synthetic FastAPI `TestClient` + SQLite fixtures and `MockAIProvider`.
- **Flags:**
  - `synthetic`: `true`
  - `semantic_support_proven`: `false`

> [!IMPORTANT]
> This benchmark deterministically verifies member-card coverage/origin boundaries, 14-section handover completeness, deleted/superseded/private source exclusion, cross-tenant/cross-project isolation, immutable approval versioning, Day 1 & Week 1 onboarding assembly, scoped Q&A citations/abstention, and grant expiration/revocation. Because it uses synthetic fixtures and `MockAIProvider`, it does **not** prove live LLM semantic quality.

---

## 2. Aggregate Metrics (Observed Run)

| Metric | Observed Value |
| --- | --- |
| `total_cases` | `25` |
| `passed_cases` | `25` |
| `citation_validity_rate` | `1.0` |
| `source_authorization_correctness` | `1.0` |
| `unsupported_claim_rate` | `0.0` |
| `abstention_correctness_rate` | `1.0` |
| `contradiction_preservation_rate` | `1.0` |
| `handover_completeness_rate` | `1.0` |
| `task_disposition_correctness` | `1.0` |
| `cross_tenant_leakage_count` | `0` |
| `private_data_leakage_count` | `0` |
| `approval_version_integrity` | `true` |
| `access_expiry_correctness` | `true` |
| `synthetic` | `true` |
| `semantic_support_proven` | `false` |

---

## 3. 25-Category Case Breakdown

| # | Category Key | Score | Verified Outcome |
| --- | --- | --- | --- |
| 1 | `1_complete_handover_generation` | 1 / 1 | Generated full 14-section handover snapshot with clean source references. |
| 2 | `2_incomplete_source_information` | 1 / 1 | Incomplete project sources explicitly recorded in `missing_knowledge` & gaps. |
| 3 | `3_conflicting_task_ownership` | 1 / 1 | Generating handover did not silently mutate task owner or confirm transfer. |
| 4 | `4_contradictory_decisions` | 1 / 1 | Proposed decision remained non-approved and contradicted fact preserved in knowledge gaps. |
| 5 | `5_deleted_source_records` | 1 / 1 | Deleted document and source record excluded from handover evidence pack. |
| 6 | `6_superseded_documents` | 1 / 1 | Superseded `DocumentVersion` source excluded cleanly from handover. |
| 7 | `7_invalid_citations` | 1 / 1 | Invalid/deleted source IDs never included as verified citations. |
| 8 | `8_unsupported_claims` | 1 / 1 | Unsourced AI interpretation omitted from verified facts and surfaced as gap. |
| 9 | `9_missing_next_steps` | 1 / 1 | Tasks lacking next actions explicitly flagged in knowledge gaps. |
| 10 | `10_no_incoming_member_assigned` | 1 / 1 | Handover initiation succeeded without requiring known incoming member. |
| 11 | `11_departing_member_unavailable` | 1 / 1 | Unavailable override enforced mandatory reason and recorded honest approval type. |
| 12 | `12_incorrect_task_disposition` | 1 / 1 | Rejected invalid `'completed'` disposition while preserving valid `needs_rework` item. |
| 13 | `13_private_conversation_exclusion` | 1 / 1 | Departing member `private_ai` conversation excluded from cards and handovers. |
| 14 | `14_cross_project_source_attempts` | 1 / 1 | Cross-project handover and documents isolated safely. |
| 15 | `15_cross_tenant_source_attempts` | 1 / 1 | Cross-organization member card and handover requests denied. |
| 16 | `16_github_contribution_attribution` | 1 / 1 | Commit authorship labeled inferred activity rather than confirmed ownership. |
| 17 | `17_code_map_relevance` | 1 / 1 | Code Map component ownership and architecture section reflected accurately. |
| 18 | `18_day_1_onboarding_quality` | 1 / 1 | Day 1 plan delivered authorized docs, code areas, and blockers. |
| 19 | `19_week_1_onboarding_quality` | 1 / 1 | Week 1 plan delivered prioritized tasks with source provenance and no fake deadlines. |
| 20 | `20_expired_access` | 1 / 1 | Expired access grant denied both onboarding and handover Q&A with 403. |
| 21 | `21_revoked_access` | 1 / 1 | Revoked access grant took effect immediately across handover endpoints. |
| 22 | `22_duplicate_approval_attempts` | 1 / 1 | Duplicate approval on immutable v2 rejected with 409. |
| 23 | `23_stale_handover_versions` | 1 / 1 | Superseded v1 approval rejected cleanly; v2 dual approval succeeded. |
| 24 | `24_missing_source_provenance` | 1 / 1 | Verified source provenance present on grounded Q&A; missing provenance claims stayed unverified. |
| 25 | `25_unanswerable_incoming_member_questions` | 1 / 1 | Unanswerable incoming-member question abstained with open-question escalation prompt. |
