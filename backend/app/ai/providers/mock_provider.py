"""Deterministic mock AIProvider for offline development and automated tests."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel

from backend.app.ai.providers.base import AIProvider, AIRequest, AIResponse

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_SOURCE_ID_RE = re.compile(r"Source ID:\s*([^\s\n]+)")
_SOURCE_DATA_RE = re.compile(r"<source_data>\s*(.*?)\s*</source_data>", re.DOTALL)
_CONTEXT_BLOCK_RE = re.compile(r"<permitted_context>\s*(.*?)\s*</permitted_context>", re.DOTALL)
_CITATION_ID_RE = re.compile(r"\[([A-Za-z0-9_-]+)\]")


class MockAIProvider(AIProvider):
    """Deterministic, zero-network AIProvider grounded in provided context blocks."""

    provider_name = "mock_deterministic"
    model_name = "mock-grounded-v1"

    async def generate(self, request: AIRequest) -> AIResponse:
        context_match = _CONTEXT_BLOCK_RE.search(request.user_prompt)
        context_text = context_match.group(1).strip() if context_match else ""
        if not context_text or context_text == "<empty />":
            content = (
                "Insufficient evidence: No permitted project sources matched your question. "
                "I cannot provide an answer without supporting project records."
            )
        else:
            cited_ids = sorted(set(_CITATION_ID_RE.findall(context_text)))[:5]
            lines = [
                line.strip()
                for line in context_text.splitlines()
                if line.strip() and not line.strip().startswith("<")
            ]
            summary = " ".join(lines[:3])[:450]
            citations_str = ", ".join(cited_ids) if cited_ids else "none"
            content = (
                f"Grounded summary from permitted sources ({citations_str}): {summary}\n\n"
                "Note: Verified source excerpts are cited above; any synthesis remains an "
                "interpretation requiring human confirmation where evidence is partial."
            )

        return AIResponse(
            content=content,
            provider=self.provider_name,
            model=self.model_name,
            prompt_version=request.prompt_version,
            input_tokens=max(1, len(request.user_prompt) // 4),
            output_tokens=max(1, len(content) // 4),
            latency_ms=1.0,
            finish_reason="stop",
        )

    async def generate_structured(
        self,
        request: AIRequest,
        schema: type[SchemaT],
    ) -> SchemaT:
        source_id_match = _SOURCE_ID_RE.search(request.user_prompt)
        data_match = _SOURCE_DATA_RE.search(request.user_prompt)
        source_id = source_id_match.group(1) if source_id_match else "unknown_source"
        raw_text = data_match.group(1).strip() if data_match else ""

        # Extract the first meaningful sentence (>= 12 chars) safely as untrusted data.
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw_text) if len(s.strip()) >= 12]
        snippet = sentences[0] if sentences else raw_text[:240]

        payload: dict[str, object] = {}
        fields = schema.model_fields
        if "claims" in fields:
            if snippet:
                payload["claims"] = [
                    {
                        "claim_id": f"ext_{source_id[:16]}",
                        "claim": snippet[:300],
                        "claim_type": "project_fact",
                        "origin": "observed_in_record",
                        "source_ids": [source_id],
                        "supporting_text": snippet[:400],
                        "validation_status": "unresolved",
                    }
                ]
            else:
                payload["claims"] = []
        return schema.model_validate(payload)

    async def generate_stream(self, request: AIRequest) -> AsyncIterator[str]:
        response = await self.generate(request)
        for token in response.content.split(" "):
            yield token + " "
