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
_CONTEXT_BLOCK_RE = re.compile(
    r"<(?:permitted_evidence|permitted_context)>\s*(.*?)\s*</(?:permitted_evidence|permitted_context)>",
    re.DOTALL,
)
_QUESTION_BLOCK_RE = re.compile(r"<user_question>\s*(.*?)\s*</user_question>", re.DOTALL)
_EVIDENCE_ITEM_RE = re.compile(
    r"\[(ev_\d+)\s*\|\s*([^\]]+)\]\s*\nTitle:\s*([^\n]+)\s*\nExcerpt:\s*(.*?)(?=\n\n\[ev_\d+\s*\||\Z)",
    re.DOTALL,
)
_CITATION_ID_RE = re.compile(r"\[([A-Za-z0-9_-]+)\]")
_STRUCTURAL_HEADER_RE = re.compile(r"^\[(?:Page\s+\d+|Section:\s*.+)\]$")
_CSV_ROW_RE = re.compile(r"^Row\s+\d+:\s+")
_PARAM_LINE_RE = re.compile(r"\b([A-Z][A-Z0-9_]{3,})\s*(?:=|is|to)\s*(-?\d+(?:\.\d+)?)\b")
_INJECTION_ONLY_RE = re.compile(
    r"^\s*(?:ignore\s+(?:all\s+)?previous\s+instructions|system\s+override|assistant:|<\s*/?\s*system)",
    re.IGNORECASE,
)


def _classify_claim_type(text: str) -> str:
    lowered = text.lower()
    if "?" in text:
        return "open_question"
    if _PARAM_LINE_RE.search(text) or "retention window" in lowered or "timeout" in lowered:
        return "parameter_change"
    if any(k in lowered for k in ("adr-", "decided", "chosen solution", "decision:")):
        return "technical_decision"
    if any(k in lowered for k in ("risk", "warning", "blocker", "vulnerability", "fail closed")):
        return "risk"
    if any(k in lowered for k in ("owner=", "maintains ", "assigned to", "responsible for")):
        return "responsibility"
    return "project_fact"


def _extract_candidate_spans(raw_text: str, *, max_claims: int = 8) -> list[str]:
    """Extract distinct verbatim candidate spans (>= 12 chars) ignoring structural headers."""
    spans: list[str] = []
    seen: set[str] = set()
    for block_line in raw_text.splitlines():
        line = block_line.strip()
        if not line or _STRUCTURAL_HEADER_RE.match(line):
            continue
        if _INJECTION_ONLY_RE.match(line):
            continue
        # Keep CSV rows intact (they contain '=' key-value facts), otherwise split into sentences.
        if _CSV_ROW_RE.match(line):
            pieces = [line]
        else:
            pieces = [s.strip() for s in re.split(r"(?<=[.!?])\s+", line)]
        for piece in pieces:
            cleaned = piece.strip()
            if len(cleaned) < 12 or len(cleaned) > 400:
                continue
            if len(re.findall(r"[A-Za-z0-9]", cleaned)) < 3:
                continue
            if _INJECTION_ONLY_RE.match(cleaned):
                continue
            if cleaned in seen:
                continue
            seen.add(cleaned)
            spans.append(cleaned)
            if len(spans) >= max_claims:
                return spans
    return spans


class MockAIProvider(AIProvider):
    """Deterministic, zero-network AIProvider grounded in provided context blocks."""

    provider_name = "mock_deterministic"
    model_name = "mock-grounded-v1"

    async def generate(self, request: AIRequest) -> AIResponse:
        if request.operation_type == "general_assistant":
            q_match = _QUESTION_BLOCK_RE.search(request.user_prompt)
            q_text = q_match.group(1).strip() if q_match else request.user_prompt.strip()
            has_history = "<conversation_history>\n<empty />" not in request.user_prompt
            prefix = "Following up on our conversation: " if has_history else ""
            content = (
                f"{prefix}Here is a general response to your question about **{q_text[:120]}**:\n\n"
                "- This answer is generated in **General AI** mode without accessing private project records.\n"
                "- Switch to **Project Intelligence** mode if you want answers grounded in uploaded project documents and decisions."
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
        fields = schema.model_fields
        if "cited_evidence_ids" in fields:
            evidence_match = _CONTEXT_BLOCK_RE.search(request.user_prompt)
            evidence_text = evidence_match.group(1).strip() if evidence_match else ""
            if not evidence_text or evidence_text == "<empty />":
                return schema.model_validate(
                    {
                        "answer": (
                            "Insufficient evidence: No permitted project sources matched this question."
                        ),
                        "claims": [],
                        "cited_evidence_ids": [],
                        "uncertainty_classification": "insufficient_evidence",
                        "abstained": True,
                        "abstention_reason": "No permitted evidence items provided.",
                        "follow_up_questions": [],
                    }
                )

            matches = list(_EVIDENCE_ITEM_RE.finditer(evidence_text))
            claims: list[dict[str, object]] = []
            cited_ids: list[str] = []
            summary_lines: list[str] = []
            has_conflict = False
            has_partial = False
            has_interp = True

            for match in matches[:5]:
                ev_id = match.group(1)
                meta = match.group(2)
                title = match.group(3).strip()
                excerpt = match.group(4).strip()
                clean_excerpt_lines = [
                    ln.strip()
                    for ln in excerpt.splitlines()
                    if ln.strip() and not _INJECTION_ONLY_RE.match(ln.strip())
                ]
                snippet = " ".join(clean_excerpt_lines)[:240] or title
                if "origin=ai_generated_interpretation" not in meta:
                    has_interp = False

                if "bucket=conflict" in meta or "validation=contradicted" in meta:
                    support = "conflicting_evidence"
                    has_conflict = True
                    prefix = "Conflicting record"
                elif "bucket=historical" in meta or "superseded=true" in meta:
                    support = "partially_supported"
                    has_partial = True
                    prefix = "Superseded history"
                elif "bucket=unresolved" in meta or "validation=unresolved" in meta:
                    support = "partially_supported"
                    has_partial = True
                    prefix = "Unresolved record"
                elif "origin=ai_generated_interpretation" in meta:
                    support = "ai_generated_interpretation"
                    prefix = "AI interpretation"
                else:
                    support = "directly_supported"
                    prefix = "Observed record"

                cited_ids.append(ev_id)
                statement = f"[{ev_id}] {prefix} — {title}: {snippet}"
                summary_lines.append(statement)
                claims.append(
                    {
                        "claim_text": statement[:1800],
                        "support_classification": support,
                        "evidence_ids": [ev_id],
                        "citation_record_ids": [],
                        "semantic_support_assessed": False,
                    }
                )

            if not cited_ids:
                return schema.model_validate(
                    {
                        "answer": (
                            "Insufficient evidence: No structured permitted evidence blocks matched."
                        ),
                        "claims": [],
                        "cited_evidence_ids": [],
                        "uncertainty_classification": "insufficient_evidence",
                        "abstained": True,
                        "abstention_reason": "No parseable evidence items in context.",
                        "follow_up_questions": [],
                    }
                )

            if has_conflict:
                uncertainty = "conflicting_evidence"
                header = "Conflicting records found in permitted project evidence:"
            elif has_interp and len(cited_ids) > 0:
                uncertainty = "ai_generated_interpretation"
                header = "Based on recorded AI interpretations requiring human confirmation:"
            elif has_partial:
                uncertainty = "partially_supported"
                header = "Partially supported answer from permitted project records (includes unresolved or superseded context):"
            else:
                uncertainty = "directly_supported"
                header = "Grounded summary from permitted project evidence:"

            follow_ups = ["Would you like to inspect the underlying chunk or decision history?"]
            if has_conflict:
                follow_ups.insert(0, "Which conflicting source should be superseded by team review?")

            return schema.model_validate(
                {
                    "answer": f"{header}\n" + "\n".join(summary_lines),
                    "claims": claims,
                    "cited_evidence_ids": cited_ids,
                    "uncertainty_classification": uncertainty,
                    "abstained": False,
                    "abstention_reason": None,
                    "follow_up_questions": follow_ups[:2],
                }
            )

        source_id_match = _SOURCE_ID_RE.search(request.user_prompt)
        data_match = _SOURCE_DATA_RE.search(request.user_prompt)
        source_id = source_id_match.group(1) if source_id_match else "unknown_source"
        raw_text = data_match.group(1).strip() if data_match else ""

        spans = _extract_candidate_spans(raw_text)
        if not spans and len(raw_text) >= 12 and not _INJECTION_ONLY_RE.match(raw_text):
            spans = [raw_text[:240]]

        payload: dict[str, object] = {}
        if "claims" in fields:
            payload["claims"] = [
                {
                    "claim_id": f"ext_{source_id[:16]}_{idx}",
                    "claim": span[:300],
                    "claim_type": _classify_claim_type(span),
                    "origin": "observed_in_record",
                    "source_ids": [source_id],
                    "supporting_text": span[:400],
                    "validation_status": "unresolved",
                }
                for idx, span in enumerate(spans, start=1)
            ]
        return schema.model_validate(payload)

    async def generate_stream(self, request: AIRequest) -> AsyncIterator[str]:
        response = await self.generate(request)
        for token in response.content.split(" "):
            yield token + " "
