# INHERIT — Part 20.5.3: AI Provider Reliability Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Preferred Dev Model:** BharatCode `glm-5.3-flash` (free student tier; `dev_bharatcode` strictly restricted to `development`/`test` environments with `ALLOW_DEV_AI_PROVIDER=true`). No paid models used. No extra live calls made in this stage.

## 1. Error-Handling & Resilience Verification (`test_provider_resilience.py`, `test_part20_4_1_remediation.py`)

| Failure Condition | Mapped `error_category` | Retry Policy | Sanitized Logging & UX | Status |
|---|---|---|---|---|
| HTTP `401` | `auth_failed` | No retry | Request ID preserved; no secret printed | **PASS** |
| HTTP `403` | `access_denied` | No retry | Request ID preserved | **PASS** |
| HTTP `410` / `model_unavailable` | `model_unavailable` | No retry (avoids thrashing) | Clear model-unavailable message | **PASS** |
| HTTP `402` / quota codes | `quota_exhausted` | No retry | Clear billing/quota message | **PASS** |
| HTTP `429` | `rate_limited` | At most 1 bounded retry | Request ID preserved | **PASS** |
| HTTP `502`/`503`/`504` | `provider_unavailable` | At most 1 retry unless `model_unavailable` | Safe user message | **PASS** |
| Timeout / network | `timeout` / `network_error` | At most 1 bounded retry | Safe error message | **PASS** |
| Invalid / malformed JSON | `invalid_response` | At most 1 retry in `generate_structured` | Only failed field names logged | **PASS** |
| `finish_reason == "length"` | `output_budget_exhausted` | No blind retry | Verified for both empty & truncated JSON | **PASS** |

## 2. Live Inference History (Part 20.4.2 — Verified Read-Only)
- Single-attempt live runs against `glm-5.3-flash` (`v2.2-assistant`): **`5/5` succeeded**, `0` failures, `0` rejected citations, `2930.5 ms`–`6934.5 ms` latency.
- **Commercial readiness gap:** `BharatCodeDevProvider` is intentionally blocked outside `development`/`test`. A commercial provider agreement/adapter is required before customer-facing multi-tenant beta.
- **Mock vs. real distinction:** All CI, pytest, Vitest, and Playwright suites run in `AI_PROVIDER_MODE=mock`; only the documented Part 20.4.2 runs represent real BharatCode inference.
