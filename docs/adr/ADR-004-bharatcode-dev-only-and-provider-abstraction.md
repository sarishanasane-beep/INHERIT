# ADR-004: AI Provider Abstraction and Dev-Only BharatCode Boundary

- **Date:** 2026-12-09
- **Status:** Accepted
- **Context:** BharatCode's official OpenAI-compatible API documentation and commercial multi-tenant licensing terms are not yet verified, and personal keys cannot be used for customer-facing multi-tenant inference.
- **Selected Decision:** All AI operations depend exclusively on `AIProvider` (`backend/app/ai/providers/base.py`). Include a deterministic `MockAIProvider` for automated tests and an explicit dev-only OpenAI-compatible adapter boundary guarded by `INHERIT_ENV=development` and `ALLOW_DEV_AI_PROVIDER=true`.
- **Consequences:** Prevents vendor lock-in and terms violations; production multi-tenant inference remains disabled until a commercial provider agreement is confirmed.
