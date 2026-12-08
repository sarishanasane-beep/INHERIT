# INHERIT — BharatCode & External AI Provider Due Diligence (Gate G5)

**Modules Inspected:** [base.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/base.py), [factory.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/factory.py), [bharatcode_dev.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/bharatcode_dev.py), [config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py)  
**Frontend Disclosure:** [AssistantPanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/AssistantPanel.tsx), [KnowledgePanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/KnowledgePanel.tsx)  
**Current Status:** **NOT VERIFIED** for production inference (`MockAIProvider` verified locally; `BharatCodeDevProvider` remains disabled in `staging`/`production`)

---

## 1. Exact Technical Assumptions Observed in `BharatCodeDevProvider`

The following behaviors reflect exact source code in [bharatcode_dev.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/bharatcode_dev.py) and **must NOT be assumed to match BharatCode's official production API without vendor documentation**:

| Dimension | Actual Implementation in Code | Assumption / Risk to Verify Externally |
| --- | --- | --- |
| **Environment Guard** | `__init__` raises `AIProviderNotConfiguredError` if `inherit_env not in {"development", "test"}`, if `not allow_dev_ai_provider`, or if key/base URL/model are empty. | Intentionally blocks staging/production until a verified commercial adapter replaces `dev_bharatcode`. |
| **Base URL & Path** | Concatenates `f"{self._base_url}/chat/completions"` onto `BHARATCODE_BASE_URL`. | Assumes an OpenAI-style `/chat/completions` path suffix and bearer auth; unverified against official BharatCode endpoint docs. |
| **Authentication** | Sends HTTP header `Authorization: Bearer <BHARATCODE_API_KEY>` backend-only (never exposed to browser). | Verify official header name, token rotation rules, and IP/key scoping. |
| **Model Configuration** | Uses `request.model or self._default_model` (`BHARATCODE_MODEL`) in JSON payload alongside `temperature` and optional `max_tokens`. | Confirm exact model IDs, context window limits, pricing per 1M input/output tokens, and parameter support (`temperature=0.0`). |
| **Request / Response Schema** | Expects `choices[0].message.content`, `choices[0].finish_reason`, and `usage.prompt_tokens` / `usage.completion_tokens`. | Unverified whether live BharatCode returns identical JSON fields or alternative usage keys. |
| **Structured Outputs** | `generate_structured` does **not** pass `response_format` / JSON schema enforcement; it calls `_post_chat` up to 2 times and runs `json.loads(response.content)` + `schema.model_validate(...)`. | Verify whether provider supports strict JSON Schema / `response_format` to reduce schema parse retries. |
| **Streaming Behavior** | `generate_stream` calls `await self.generate(request)` and yields the entire response as a single chunk (`stream: true` SSE is **not** implemented). | Acceptable for MVP non-streaming endpoints; implement real SSE parser if streaming UX is added later. |
| **Timeouts, Retries & Limits** | Uses `httpx.AsyncClient(timeout=request.timeout_seconds)` (default `30.0s`, bounds `0 < t <= 300.0`), retries up to 1 extra time (`range(2)`) on `httpx.HTTPError` or HTTP `{429, 502, 503, 504}` without exponential backoff/jitter. | Add `Retry-After` / backoff handling before production traffic; align with per-org quota (`AI_DAILY_TOKEN_LIMIT_PER_ORG`). |
| **Error Handling** | Maps `401`/`403` -> `AIProviderError("AI provider authentication failed.")`, `429` -> rate limit error, `>= 400` -> generic status code error (never leaks API key). | Confirm error payloads do not require vendor-specific quota classification. |

---

## 2. Official Contractual & Legal Information Required Before Sending Customer Content

Do **not** transmit private customer project documents or source text to BharatCode (or any alternative commercial AI provider) until the user/legal owner obtains written verification of:
1. **Official API Specification:** Canonical base URL, endpoints, TLS requirements, auth scheme, model catalog, and rate limits (RPM / TPM).
2. **Data Processing & Retention Policy:** Written confirmation of Zero Data Retention (ZDR) or exact prompt/completion retention window, and explicit **opt-out of model training** on customer inputs/outputs.
3. **Data Residency & Subprocessors:** Regions where prompts and logs are processed and stored, plus any downstream LLM subprocessors.
4. **Commercial Agreement & SLA:** Approved commercial/SaaS license (beyond hackathon/personal dev keys), DPA/confidentiality terms, uptime SLA, and spend hard caps/alerts.

---

## 3. Secret Handling & User Transparency Guardrails

- **Backend-Only Secrets:** `BHARATCODE_API_KEY` (and any future commercial AI key) exists solely in `backend/app/core/config.py` (`Settings`) and backend process env vars — never bundled into `frontend/` or logged.
- **No Silent Mock Fallback:** `build_ai_provider` refuses `mock` silently in `staging` and forbids `mock` in `production`.
- **In-App Processing Disclosure:** Updated [AssistantPanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/AssistantPanel.tsx#L146-L151) and [KnowledgePanel.tsx](file:///D:/Projects/INHERIT/frontend/src/features/workspace/KnowledgePanel.tsx#L351-L357) to explicitly notify users whenever questions or project source excerpts may be sent to an external configured AI provider.
