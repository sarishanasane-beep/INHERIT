"""Development-only OpenAI-compatible BharatCode adapter boundary.

Strictly disabled in staging/production and blocked unless ALLOW_DEV_AI_PROVIDER=true,
official BHARATCODE_BASE_URL / BHARATCODE_MODEL / BHARATCODE_API_KEY are configured,
and never authorized for customer-facing multi-tenant inference without a commercial
license agreement.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from backend.app.ai.providers.base import (
    AIProvider,
    AIProviderError,
    AIProviderNotConfiguredError,
    AIRequest,
    AIResponse,
)
from backend.app.core.config import Settings

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_FENCED_JSON_RE = re.compile(
    r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$",
    re.DOTALL | re.IGNORECASE,
)


_SAFE_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _extract_upstream_error_code(resp: httpx.Response) -> str | None:
    """Safely extract a sanitized upstream error code without exposing raw payload text."""
    try:
        payload = resp.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    err = payload.get("error")
    if isinstance(err, dict):
        for key in ("code", "type"):
            val = err.get(key)
            if isinstance(val, str) and _SAFE_CODE_RE.match(val.strip()):
                return val.strip()
    elif isinstance(err, str) and _SAFE_CODE_RE.match(err.strip()):
        return err.strip()
    return None


def _build_http_provider_error(
    *,
    status_code: int,
    model: str,
    err_code: str | None,
    req_id: str | None,
) -> AIProviderError:
    req_id_suffix = f" [request_id={req_id}]" if req_id else ""
    code_suffix = f" [{err_code}]" if err_code else ""

    if status_code == 401:
        return AIProviderError(
            f"AI provider authentication failed (HTTP 401).{code_suffix}{req_id_suffix}",
            error_category="auth_failed",
            status_code=401,
            upstream_error_code=err_code,
            request_id=req_id,
            user_message="AI provider authentication failed. Check server API credentials.",
        )
    if status_code == 403:
        return AIProviderError(
            f"AI provider access denied (HTTP 403).{code_suffix}{req_id_suffix}",
            error_category="access_denied",
            status_code=403,
            upstream_error_code=err_code,
            request_id=req_id,
            user_message="AI provider access denied for the configured model or account.",
        )
    if status_code == 410:
        return AIProviderError(
            f"AI provider model retired (HTTP 410 retired_model).{req_id_suffix}",
            error_category="model_unavailable",
            status_code=410,
            upstream_error_code=err_code or "retired_model",
            request_id=req_id,
            user_message=(
                f"Configured AI model '{model}' has been retired upstream (HTTP 410). "
                "Please select a supported model."
            ),
        )
    if err_code == "model_unavailable":
        return AIProviderError(
            f"AI provider model '{model}' unavailable (HTTP {status_code}).{code_suffix}{req_id_suffix}",
            error_category="model_unavailable",
            status_code=status_code,
            upstream_error_code=err_code,
            request_id=req_id,
            user_message=(
                f"Configured AI model '{model}' is currently unavailable upstream "
                f"({err_code}). Please try again later or select an available model."
            ),
        )
    if status_code == 402 or err_code in {"insufficient_quota", "quota_exceeded", "billing_hard_limit_reached"}:
        return AIProviderError(
            f"AI provider quota exhausted (HTTP {status_code}).{code_suffix}{req_id_suffix}",
            error_category="quota_exhausted",
            status_code=status_code,
            upstream_error_code=err_code,
            request_id=req_id,
            user_message="AI provider quota has been exhausted. Check provider billing or limits.",
        )
    if status_code == 429:
        return AIProviderError(
            f"AI provider rate limit exceeded (HTTP 429).{code_suffix}{req_id_suffix}",
            error_category="rate_limited",
            status_code=429,
            upstream_error_code=err_code,
            request_id=req_id,
            user_message="AI provider rate limit exceeded. Please wait a moment and try again.",
        )
    if status_code in {502, 503, 504}:
        return AIProviderError(
            f"AI provider temporarily unavailable (HTTP {status_code}).{code_suffix}{req_id_suffix}",
            error_category="provider_unavailable",
            status_code=status_code,
            upstream_error_code=err_code,
            request_id=req_id,
            user_message="AI provider is temporarily unavailable. Please try again shortly.",
        )
    return AIProviderError(
        f"AI provider error (HTTP {status_code}).{code_suffix}{req_id_suffix}",
        error_category="provider_error",
        status_code=status_code,
        upstream_error_code=err_code,
        request_id=req_id,
        user_message=f"AI provider returned an error (HTTP {status_code}). Please try again.",
    )


def extract_valid_json_payload(raw_text: str) -> object:
    """Parse raw JSON or a single fenced JSON block without inventing missing fields."""
    stripped = raw_text.strip()
    if not stripped:
        raise json.JSONDecodeError("Empty response content", raw_text, 0)
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        fenced = _FENCED_JSON_RE.match(stripped)
        if fenced:
            return json.loads(fenced.group(1).strip())
        raise


class BharatCodeDevProvider(AIProvider):
    """Development-only adapter for OpenAI-compatible BharatCode experiments."""

    provider_name = "bharatcode_dev_only"

    def __init__(self, settings: Settings) -> None:
        if settings.inherit_env not in {"development", "test"}:
            raise AIProviderNotConfiguredError(
                "BharatCodeDevProvider is restricted to development/test environments."
            )
        if not settings.allow_dev_ai_provider:
            raise AIProviderNotConfiguredError(
                "Dev AI provider is disabled (set ALLOW_DEV_AI_PROVIDER=true only for dev spikes)."
            )
        if (
            not settings.bharatcode_api_key
            or not settings.bharatcode_base_url
            or not settings.bharatcode_model
        ):
            raise AIProviderNotConfiguredError(
                "BHARATCODE_API_KEY, BHARATCODE_BASE_URL, and BHARATCODE_MODEL must all be set."
            )
        self._api_key = settings.bharatcode_api_key
        self._base_url = settings.bharatcode_base_url.rstrip("/")
        self._default_model = settings.bharatcode_model

    async def _post_chat(self, request: AIRequest) -> AIResponse:
        model = request.model or self._default_model
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, object] = {
            "model": model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "temperature": request.temperature,
        }
        if request.max_tokens is not None:
            body["max_tokens"] = request.max_tokens
        if request.json_mode:
            body["response_format"] = {"type": "json_object"}

        last_error: Exception | None = None
        for attempt in range(2):
            start = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
                    resp = await client.post(url, headers=headers, json=body)
                latency_ms = (time.perf_counter() - start) * 1000.0
            except httpx.HTTPError as exc:
                last_error = exc
                continue

            req_id = resp.headers.get("x-request-id")
            req_id_suffix = f" [request_id={req_id}]" if req_id else ""
            if resp.status_code == 400 and "response_format" in body and attempt == 0:
                body.pop("response_format", None)
                continue
            if resp.status_code >= 400:
                err_code = _extract_upstream_error_code(resp)
                is_quota = err_code in {"insufficient_quota", "quota_exceeded", "billing_hard_limit_reached"}
                is_permanent_model = err_code == "model_unavailable" or resp.status_code == 410
                if (
                    resp.status_code in {429, 502, 503, 504}
                    and attempt == 0
                    and not is_quota
                    and not is_permanent_model
                ):
                    continue
                raise _build_http_provider_error(
                    status_code=resp.status_code,
                    model=model,
                    err_code=err_code,
                    req_id=req_id,
                )

            try:
                data = resp.json()
                if isinstance(data, dict) and data.get("error"):
                    err_code = _extract_upstream_error_code(resp)
                    raise AIProviderError(
                        f"AI provider returned an error response.{req_id_suffix}",
                        error_category=err_code or "provider_error",
                        upstream_error_code=err_code,
                        request_id=req_id,
                        user_message="AI provider returned an error response. Please try again.",
                    )
                choice = data["choices"][0]
                message = choice["message"]
                finish_reason = choice.get("finish_reason")
                tool_calls = message.get("tool_calls")
                raw_content = message.get("content")
                content = "" if raw_content is None else str(raw_content)
                usage = data.get("usage") or {}
            except AIProviderError:
                raise
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise AIProviderError(
                    f"Malformed AI provider response payload.{req_id_suffix}",
                    error_category="invalid_response",
                    request_id=req_id,
                    user_message="AI provider returned an invalid response. Please try again.",
                ) from exc

            if tool_calls and not content.strip():
                raise AIProviderError(
                    f"AI provider returned incomplete tool calls without content.{req_id_suffix}",
                    error_category="invalid_response",
                    request_id=req_id,
                    user_message="AI provider returned an incomplete response. Please try again.",
                )
            if not content.strip():
                if finish_reason == "length":
                    raise AIProviderError(
                        f"AI provider output budget exhausted (finish_reason=length).{req_id_suffix}",
                        error_category="output_budget_exhausted",
                        request_id=req_id,
                        user_message="AI response exceeded output budget before completing. Please narrow your question.",
                    )
                raise AIProviderError(
                    f"AI provider returned empty output.{req_id_suffix}",
                    error_category="invalid_response",
                    request_id=req_id,
                    user_message="AI provider returned an empty response. Please try again.",
                )

            return AIResponse(
                content=content,
                provider=self.provider_name,
                model=model,
                prompt_version=request.prompt_version,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                latency_ms=latency_ms,
                finish_reason=finish_reason,
                request_id=req_id,
            )

        if isinstance(last_error, httpx.TimeoutException):
            raise AIProviderError(
                f"AI provider network failure (timeout) after bounded retry: {type(last_error).__name__}.",
                error_category="timeout",
                user_message="AI provider request timed out. Please try again.",
            )
        raise AIProviderError(
            f"AI provider network failure after bounded retry: {type(last_error).__name__}.",
            error_category="network_error",
            user_message="AI provider network connection failed. Please try again.",
        )

    async def generate(self, request: AIRequest) -> AIResponse:
        return await self._post_chat(request)

    async def generate_structured(
        self,
        request: AIRequest,
        schema: type[SchemaT],
    ) -> SchemaT:
        structured_req = request.model_copy(
            update={
                "json_mode": True,
                "max_tokens": min(request.max_tokens or 3072, 4096),
            }
        )
        last_failure_reason = "AI provider failed to return valid structured output."
        last_request_id: str | None = None
        for _ in range(2):
            response = await self._post_chat(structured_req)
            last_request_id = response.request_id
            req_id_suffix = f" [request_id={response.request_id}]" if response.request_id else ""
            if response.finish_reason == "length":
                raise AIProviderError(
                    f"AI provider output budget exhausted (finish_reason=length).{req_id_suffix}",
                    error_category="output_budget_exhausted",
                    request_id=response.request_id,
                    user_message="AI response exceeded output budget before completing. Please narrow your question.",
                )
            try:
                raw = extract_valid_json_payload(response.content)
                return schema.model_validate(raw)
            except json.JSONDecodeError:
                last_failure_reason = (
                    f"AI provider failed to return valid structured output (malformed JSON).{req_id_suffix}"
                )
                continue
            except ValidationError as exc:
                failed_fields = ", ".join(
                    str(err["loc"][0]) if err.get("loc") else "root"
                    for err in exc.errors()[:5]
                )
                last_failure_reason = (
                    f"AI provider failed to return valid structured output "
                    f"(fields: {failed_fields}).{req_id_suffix}"
                )
                continue
        raise AIProviderError(
            last_failure_reason,
            error_category="invalid_response",
            request_id=last_request_id,
            user_message="AI provider returned invalid structured output. Please try again.",
        )

    async def generate_stream(self, request: AIRequest) -> AsyncIterator[str]:
        response = await self.generate(request)
        yield response.content
