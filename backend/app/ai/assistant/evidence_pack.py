"""Bounded EvidencePack assembly and prompt-separated ContextAssembler."""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from backend.app.ai.assistant.planner import build_retrieval_plan
from backend.app.ai.assistant.schemas import (
    EvidenceItem,
    EvidencePack,
    ExcludedEvidenceNote,
    RetrievalPlan,
)
from backend.app.ai.retrieval.keyword_search import collect_project_evidence_candidates

DEFAULT_MAX_EVIDENCE_ITEMS = 8
DEFAULT_MAX_CONTEXT_CHARS = 9600
DEFAULT_MAX_EXCERPT_CHARS = 1400
DEFAULT_MAX_HISTORY_TURNS = 6
DEFAULT_MAX_HISTORY_CHARS = 1600


def _bounded_excerpt(text: str, max_chars: int = DEFAULT_MAX_EXCERPT_CHARS) -> str:
    """Keep full chunks whenever possible; if truncation is unavoidable, preserve start and end."""
    cleaned = _strip_prompt_injection_lines(text)
    if len(cleaned) <= max_chars:
        return cleaned
    marker = "\n[... excerpt truncated ...]\n"
    usable = max(120, max_chars - len(marker))
    head_len = usable // 2
    tail_len = usable - head_len
    return f"{cleaned[:head_len].rstrip()}{marker}{cleaned[-tail_len:].lstrip()}"

_INJECTION_LINE_RE = re.compile(
    r"^\s*(?:ignore\s+(?:all\s+)?previous\s+instructions|system\s+override|assistant:|<\s*/?\s*system)",
    re.IGNORECASE,
)


def _strip_prompt_injection_lines(text: str) -> str:
    """Keep factual lines while dropping overt prompt-injection control lines from snippets."""
    kept = [line for line in text.splitlines() if not _INJECTION_LINE_RE.match(line.strip())]
    cleaned = "\n".join(kept).strip()
    return cleaned or "[Unverified text excluded due to control-marker sanitization]"


def build_evidence_pack(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    user_id: str,
    query: str,
    max_items: int = DEFAULT_MAX_EVIDENCE_ITEMS,
    max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS,
    plan: RetrievalPlan | None = None,
    allowed_record_types: set[str] | None = None,
    allowed_handover_version_ids: set[str] | None = None,
) -> EvidencePack:
    """Retrieve, filter, deduplicate, categorize, and budget-bound permitted evidence."""
    active_plan = plan or build_retrieval_plan(query)
    candidates, raw_exclusions = collect_project_evidence_candidates(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        query=active_plan.normalized_query,
        current_user_id=user_id,
        tokens_override=active_plan.tokens,
        boosted_record_types=set(active_plan.boosted_record_types),
        include_superseded=active_plan.include_superseded,
        include_private_user_ai=False,
        limit=active_plan.max_candidates,
        raw_query=active_plan.raw_query,
    )

    excluded_notes: list[ExcludedEvidenceNote] = []
    for raw_ex in raw_exclusions:
        reason = raw_ex.get("reason", "quarantined")
        if reason not in {
            "quarantined",
            "deleted",
            "superseded",
            "rejected",
            "tampered",
            "private_conversation",
            "unauthorized_handover",
        }:
            reason = "quarantined"
        excluded_notes.append(
            ExcludedEvidenceNote(
                record_type=raw_ex["record_type"],
                record_id=raw_ex["record_id"],
                reason=reason,  # type: ignore[arg-type]
            )
        )

    items: list[EvidenceItem] = []
    seen_chunk_keys: set[tuple[str | None, str | None]] = set()
    total_chars = 0
    has_direct = False
    has_contradictions = False
    has_unresolved = False
    has_interpretations = False
    has_superseded = False

    # Prefer verified/direct items and contradicted items before purely unresolved ones
    def _priority_key(hit) -> tuple[int, int, str, str]:
        is_unresolved = int(hit.validation_status == "unresolved")
        return (is_unresolved, -hit.score, hit.record_type, hit.record_id)

    for hit in sorted(candidates, key=_priority_key):
        if allowed_record_types is not None and hit.record_type not in allowed_record_types:
            excluded_notes.append(
                ExcludedEvidenceNote(
                    record_type=hit.record_type,
                    record_id=hit.record_id,
                    reason="unauthorized_handover",
                )
            )
            continue
        if (
            allowed_handover_version_ids is not None
            and hit.record_type == "handover"
            and hit.record_id not in allowed_handover_version_ids
        ):
            excluded_notes.append(
                ExcludedEvidenceNote(
                    record_type=hit.record_type,
                    record_id=hit.record_id,
                    reason="unauthorized_handover",
                )
            )
            continue
        if hit.chunk_id and hit.source_id:
            ch_key = (hit.source_id, hit.chunk_id)
            if ch_key in seen_chunk_keys:
                excluded_notes.append(
                    ExcludedEvidenceNote(
                        record_type=hit.record_type,
                        record_id=hit.record_id,
                        reason="duplicate",
                    )
                )
                continue
            seen_chunk_keys.add(ch_key)

        raw_excerpt = (hit.full_excerpt or hit.snippet or hit.title).strip()
        excerpt = _bounded_excerpt(raw_excerpt, DEFAULT_MAX_EXCERPT_CHARS)

        if len(items) >= max_items or (total_chars + len(excerpt) > max_context_chars and items):
            excluded_notes.append(
                ExcludedEvidenceNote(
                    record_type=hit.record_type,
                    record_id=hit.record_id,
                    reason="budget_trimmed",
                )
            )
            continue

        if hit.superseded or hit.validation_status == "superseded":
            bucket = "historical"
            has_superseded = True
        elif hit.validation_status == "contradicted" or hit.contradicts_fact_ids:
            bucket = "conflict"
            has_contradictions = True
        elif hit.origin == "ai_generated_interpretation":
            bucket = "interpretation"
            has_interpretations = True
        elif hit.validation_status == "unresolved":
            bucket = "unresolved"
            has_unresolved = True
        else:
            bucket = "direct"
            has_direct = True

        ev_id = f"ev_{len(items) + 1}"
        total_chars += len(excerpt)
        items.append(
            EvidenceItem(
                evidence_id=ev_id,
                organization_id=organization_id,
                project_id=project_id,
                record_type=hit.record_type,
                record_id=hit.record_id,
                source_id=hit.source_id,
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                document_version=hit.document_version,
                title=hit.title[:300],
                excerpt=excerpt,
                location_label=hit.location_label,
                origin=hit.origin or "observed_in_record",
                validation_status=hit.validation_status,
                review_status=hit.review_status,
                superseded=hit.superseded,
                checksum_or_version=hit.checksum_or_version,
                contradicts_record_ids=hit.contradicts_fact_ids,
                bucket=bucket,
                score=hit.score,
                selection_reason=f"intent={active_plan.intent.value};score={hit.score}",
            )
        )

    return EvidencePack(
        organization_id=organization_id,
        project_id=project_id,
        plan=active_plan,
        items=items,
        excluded_notes=excluded_notes,
        total_chars=total_chars,
        max_chars=max_context_chars,
        has_direct_support=has_direct,
        has_contradictions=has_contradictions,
        has_unresolved=has_unresolved,
        has_interpretations=has_interpretations,
        has_superseded_history=has_superseded,
        has_missing_evidence=not items,
    )


def assemble_evidence_context(
    pack: EvidencePack,
    *,
    history_turns: list[tuple[str, str]] | None = None,
) -> tuple[list[str], list[str]]:
    """Assemble bounded, prompt-separated evidence blocks and sanitized history turns."""
    evidence_blocks: list[str] = []
    for item in pack.items:
        meta_parts = [
            f"type={item.record_type}",
            f"record_id={item.record_id}",
            f"bucket={item.bucket}",
            f"origin={item.origin}",
            f"validation={item.validation_status or 'observed'}",
        ]
        if item.review_status:
            meta_parts.append(f"review={item.review_status}")
        if item.superseded:
            meta_parts.append("superseded=true")
        if item.location_label:
            meta_parts.append(f"location={item.location_label}")
        if item.contradicts_record_ids:
            meta_parts.append(f"conflicts_with={','.join(item.contradicts_record_ids[:3])}")
        header = f"[{item.evidence_id} | {' | '.join(meta_parts)}]"
        evidence_blocks.append(f"{header}\nTitle: {item.title}\nExcerpt: {item.excerpt}")

    history_lines: list[str] = []
    used_chars = 0
    for role, content in (history_turns or [])[-DEFAULT_MAX_HISTORY_TURNS:]:
        sanitized = _strip_prompt_injection_lines(content)[:320]
        entry = f"{role}: {sanitized}"
        if used_chars + len(entry) > DEFAULT_MAX_HISTORY_CHARS:
            break
        used_chars += len(entry)
        history_lines.append(entry)

    return evidence_blocks, history_lines
