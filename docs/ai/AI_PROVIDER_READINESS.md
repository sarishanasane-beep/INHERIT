# INHERIT — AI Provider & BharatCode Readiness Assessment (Workstream K)

## 1. Architecture Status
- **Interfaces:** `AIProvider` and `EmbeddingProvider` remain cleanly separated in `backend/app/ai/providers/base.py`.
- **Active Test/Local Provider:** `MockAIProvider` (`backend/app/ai/providers/mock_provider.py`) — zero network dependency, grounded strictly in `<source_data>` / `<permitted_context>`, abstains when context is empty.
- **Dev-Only Adapter:** `BharatCodeDevProvider` (`backend/app/ai/providers/bharatcode_dev.py`) enforces `inherit_env in {"development", "test"}`, `ALLOW_DEV_AI_PROVIDER=true`, 30s default timeout, bounded retries (max 2 attempts), HTTP 401/403/429/5xx handling, and JSON/Pydantic schema validation.

## 2. Commercial & Legal Blockers
- **Personal Account Restriction:** Individual BharatCode credentials must **never** be used as a hosted multi-tenant inference gateway for third-party customers unless a commercial agreement is executed.
- **Unverified Official Metadata:** Official BharatCode API base URL, model IDs, pricing, rate limits, and data retention/residency terms remain unverified and are **NOT** hardcoded anywhere.
- **Readiness Verdict:** **NOT READY** for commercial multi-tenant AI inference; ready for offline/mock testing and isolated dev-only verification once official BharatCode credentials & terms are confirmed.

## 3. Prompt 13 Contract & Mock Provider Verification
- `MockAIProvider.generate_structured` now extracts up to 8 distinct verbatim candidate spans across multi-chunk sources while filtering out structural markers (`[Page N]`, `[Section: ...]`) and common prompt-injection lines (`IGNORE ALL PREVIOUS INSTRUCTIONS`, `<system>`, etc.).
- `test_bharatcode_dev_provider_contract_and_failure_guards` in `backend/tests/test_knowledge_benchmark.py` verifies `BharatCodeDevProvider` against a local `httpx.MockTransport` covering staging/prod fail-closed rejection, retry on transient 503 + valid JSON Pydantic parsing, timeout handling, malformed payload fail-closed errors, and non-empty base-URL/model guards. Live network calls to BharatCode remain disabled pending verified official API docs and commercial terms.

## 4. Prompt 14 Assistant Orchestration Readiness
- Assistant requests route through `backend/app/ai/assistant/orchestrator.py`, enforcing org AI budget limits prior to inference, atomic `idempotency_key` replay before deducting budget, zero billed tokens on fail-closed provider errors (`HTTP 503`), and deterministic post-generation citation/claim validation (`backend/app/ai/assistant/validator.py`).
- `MockAIProvider` now supports both extraction schemas (`claims`) and structured assistant synthesis (`AssistantStructuredAnswer`), enabling full offline evaluation without exposing credentials or altering production inference boundaries.
