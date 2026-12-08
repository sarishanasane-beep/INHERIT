"""Development-only OpenAI-compatible BharatCode adapter boundary.

Strictly disabled in staging/production and blocked unless ALLOW_DEV_AI_PROVIDER=true,
official BHARATCODE_BASE_URL / BHARATCODE_MODEL / BHARATCODE_API_KEY are configured,
and never authorized for customer-facing multi-tenant inference without a commercial
license agreement.
"""

from __future__ import annotations

import json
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

            if resp.status_code in {429, 502, 503, 504} and attempt == 0:
                continue
            if resp.status_code in {401, 403}:
                raise AIProviderError("AI provider authentication failed.")
            if resp.status_code == 429:
                raise AIProviderError("AI provider rate limit exceeded.")
            if resp.status_code >= 400:
                raise AIProviderError(f"AI provider error (HTTP {resp.status_code}).")

            try:
                data = resp.json()
                choice = data["choices"][0]
                content = str(choice["message"]["content"])
                usage = data.get("usage") or {}
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise AIProviderError("Malformed AI provider response payload.") from exc

            return AIResponse(
                content=content,
                provider=self.provider_name,
                model=model,
                prompt_version=request.prompt_version,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                latency_ms=latency_ms,
                finish_reason=choice.get("finish_reason"),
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
        for _ in range(2):
            response = await self._post_chat(request)
            try:
                raw = json.loads(response.content)
                return schema.model_validate(raw)
            except (json.JSONDecodeError, ValidationError):
                continue
        raise AIProviderError("AI provider failed to return valid structured output.")

    async def generate_stream(self, request: AIRequest) -> AsyncIterator[str]:
        response = await self.generate(request)
        yield response.content
