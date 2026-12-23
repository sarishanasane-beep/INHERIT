# INHERIT — Part 20.6.4: AI Provider & Mock/Live Boundary Closure

**Date:** 2026-12-20  
**Status:** **CLOSED (dev-only provider; commercial adapter required for external beta)**

- **Structured error taxonomy (`base.py`, `bharatcode_dev.py`):** `auth_failed` (401), `access_denied` (403), `model_unavailable` (410 / `model_unavailable`, no retry), `quota_exhausted` (402 / quota codes, no retry), `rate_limited` (429), `provider_unavailable` (502/503/504), `timeout`, `network_error`, `invalid_response`, `output_budget_exhausted` (`finish_reason == "length"`).
- **Truthfulness boundary:** `BharatCodeDevProvider` blocked outside `development`/`test`. All CI/automated tests run in `AI_PROVIDER_MODE=mock`. Live `glm-5.3-flash` evidence (`5/5`, Part 20.4.2) is documented separately and never conflated with mock tests.
- **No extra live calls** executed in Part 20.6. No paid DeepSeek Pro or alternate provider used.
