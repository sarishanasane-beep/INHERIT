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
            if resp.status_code in {429, 502, 503, 504} and attempt == 0:
                continue
            if resp.status_code in {401, 403}:
                raise AIProviderError(f"AI provider authentication failed.{req_id_suffix}")
            if resp.status_code == 410:
                raise AIProviderError(f"AI provider model retired (HTTP 410 retired_model).{req_id_suffix}")
            if resp.status_code == 429:
                raise AIProviderError(f"AI provider rate limit exceeded.{req_id_suffix}")
            if resp.status_code >= 400:
                raise AIProviderError(f"AI provider error (HTTP {resp.status_code}).{req_id_suffix}")

            try:
                data = resp.json()
                if isinstance(data, dict) and data.get("error"):
                    raise AIProviderError(f"AI provider returned an error response.{req_id_suffix}")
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
                raise AIProviderError(f"Malformed AI provider response payload.{req_id_suffix}") from exc

            if tool_calls and not content.strip():
                raise AIProviderError(
                    f"AI provider returned incomplete tool calls without content.{req_id_suffix}"
                )
            if not content.strip():
                if finish_reason == "length":
                    raise AIProviderError(
                        f"AI provider output budget exhausted (finish_reason=length).{req_id_suffix}"
                    )
                raise AIProviderError(f"AI provider returned empty output.{req_id_suffix}")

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

        raise AIProviderError(
            f"AI provider network failure after bounded retry: {type(last_error).__name__}."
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
                "max_tokens": request.max_tokens or 2048,
            }
        )
        last_failure_reason = "AI provider failed to return valid structured output."
        for _ in range(2):
            response = await self._post_chat(structured_req)
            req_id_suffix = f" [request_id={response.request_id}]" if response.request_id else ""
            if response.finish_reason == "length":
                raise AIProviderError(
                    f"AI provider output budget exhausted (finish_reason=length).{req_id_suffix}"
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
        raise AIProviderError(last_failure_reason)

    async def generate_stream(self, request: AIRequest) -> AsyncIterator[str]:
        response = await self.generate(request)
        yield response.content
