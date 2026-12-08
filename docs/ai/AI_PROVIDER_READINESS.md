# INHERIT — AI Provider & BharatCode Readiness Assessment (Workstream K)

## 1. Architecture Status
- **Interfaces:** `AIProvider` and `EmbeddingProvider` remain cleanly separated in `backend/app/ai/providers/base.py`.
- **Active Test/Local Provider:** `MockAIProvider` (`backend/app/ai/providers/mock_provider.py`) — zero network dependency, grounded strictly in `<source_data>` / `<permitted_context>`, abstains when context is empty.
- **Dev-Only Adapter:** `BharatCodeDevProvider` (`backend/app/ai/providers/bharatcode_dev.py`) enforces `inherit_env in {"development", "test"}`, `ALLOW_DEV_AI_PROVIDER=true`, 30s default timeout, bounded retries (max 2 attempts), HTTP 401/403/429/5xx handling, and JSON/Pydantic schema validation.

## 2. Commercial & Legal Blockers
- **Personal Account Restriction:** Individual BharatCode credentials must **never** be used as a hosted multi-tenant inference gateway for third-party customers unless a commercial agreement is executed.
- **Unverified Official Metadata:** Official BharatCode API base URL, model IDs, pricing, rate limits, and data retention/residency terms remain unverified and are **NOT** hardcoded anywhere.
- **Readiness Verdict:** **NOT READY** for commercial multi-tenant AI inference; ready for offline/mock testing and isolated dev-only verification once official BharatCode credentials & terms are confirmed.
