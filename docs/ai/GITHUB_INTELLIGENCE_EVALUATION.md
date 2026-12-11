# INHERIT GitHub Contribution Intelligence Evaluation (Prompt 15)

## 1. Benchmark Overview

- **Runner:** `backend/app/ai/evaluation.py::run_github_contribution_evaluation_benchmark`
- **Pytest entry point:** `backend/tests/test_github_contribution_intelligence.py::test_github_20_case_deterministic_evaluation_benchmark`
- **Execution mode:** Deterministic offline evaluation using `httpx.MockTransport` synthetic GitHub REST API payloads, AST/path rules, and `MockAIProvider`.
- **Flags:**
  - `synthetic`: `true`
  - `semantic_support_proven`: `false`

> [!IMPORTANT]
> This benchmark provides deterministic verification of URL/SSRF safety, bounded parsing, file classification, AST static import extraction, idempotent synchronization, human-in-the-loop link review (`suggested` never auto-confirmed), cross-tenant/cross-project isolation, prompt-injection stripping, Code Map provenance edges, and assistant citation/abstention logic. Because it runs against synthetic transport payloads and `MockAIProvider`, it does **not** prove live GitHub API behavior under network variance or live LLM semantic accuracy.

---

## 2. Aggregate Metrics (Observed Run)

| Metric | Observed Value |
| --- | --- |
| `total_cases` | `20` |
| `passed_cases` | `20` |
| `parsing_accuracy` | `1.0` |
| `classification_accuracy` | `1.0` |
| `linking_suggestion_precision` | `1.0` |
| `provenance_validity_rate` | `1.0` |
| `duplicate_sync_prevented` | `true` |
| `cross_tenant_leakage_count` | `0` |
| `codemap_edge_validity_rate` | `1.0` |
| `assistant_citation_validity_rate` | `1.0` |
| `abstention_correctness_rate` | `1.0` |
| `synthetic` | `true` |
| `semantic_support_proven` | `false` |

---

## 3. 20-Category Case Breakdown

| # | Category Key | Score | Verified Outcome |
| --- | --- | --- | --- |
| 1 | `1_repo_url_valid_normalization` | 1 / 1 | Normalizes `.git` public GitHub repo URL cleanly. |
| 2 | `2_repo_url_ssrf_rejected` | 1 / 1 | Non-HTTPS, private IPs, foreign hosts, credentials, and queries rejected. |
| 3 | `3_api_pagination_and_commit_parsing` | 1 / 1 | Followed `rel=next` pagination cleanly and parsed 2 commits. |
| 4 | `4_pull_request_normalization_and_commits` | 1 / 1 | Normalized merged PR `#42` and commit SHAs. |
| 5 | `5_diff_and_byte_budget_bounds` | 1 / 1 | Diff excerpt bounded strictly by configured byte cap. |
| 6 | `6_rate_limit_429_handling` | 1 / 1 | Rate limit handled cleanly while preserving existing records. |
| 7 | `7_redirect_abuse_blocked` | 1 / 1 | Disallowed API redirect host blocked before connecting. |
| 8 | `8_oversized_response_blocked` | 1 / 1 | Oversized HTTP payload rejected safely. |
| 9 | `9_private_repo_rejected` | 1 / 1 | Private repository rejected explicitly. |
| 10 | `10_deterministic_file_classification` | 1 / 1 | Deterministic path classifier identified migrations, security, tests, and docs. |
| 11 | `11_static_ast_import_extraction` | 1 / 1 | AST extracted static imports safely without executing code. |
| 12 | `12_contribution_suggestion_never_autoconfirmed` | 1 / 1 | Suggested relationships remained unconfirmed without mutating task state. |
| 13 | `13_human_confirm_and_reject_link` | 1 / 1 | Human confirmation promoted link with reviewer provenance. |
| 14 | `14_idempotent_resync_no_duplicates` | 1 / 1 | Re-sync produced 0 duplicate commits/PRs and preserved human review. |
| 15 | `15_conditional_304_and_force_push_handling` | 1 / 1 | Handled `304 Not Modified` and detected rewritten commit history cursor. |
| 16 | `16_worker_job_retry_and_cancellation` | 1 / 1 | Worker sync job supports cancel, bounded retry, and tenant isolation. |
| 17 | `17_cross_tenant_and_cross_project_isolation` | 1 / 1 | Disconnected Project B could not retrieve Project A GitHub commits. |
| 18 | `18_prompt_injection_resistance` | 1 / 1 | Prompt-injection instruction line in commit/PR data stripped before synthesis. |
| 19 | `19_code_map_node_and_provenance_edges` | 1 / 1 | Code Map built repository/directory/file/migration/test nodes with provenance edges. |
| 20 | `20_assistant_contribution_citation_and_abstention` | 1 / 1 | Assistant cited GitHub contribution records accurately and abstained on missing evidence. |
