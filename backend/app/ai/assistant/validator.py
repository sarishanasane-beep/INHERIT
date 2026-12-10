"""Deterministic citation validation, uncertainty classification, and fail-closed abstention."""

from __future__ import annotations

from backend.app.ai.assistant.schemas import (
    UNCERTAINTY_DESCRIPTIONS,
    AssistantCitationRecord,
    AssistantClaimItem,
    AssistantStructuredAnswer,
    EvidenceItem,
    EvidencePack,
    SupportClassification,
)


def validate_assistant_answer(
    generated: AssistantStructuredAnswer,
    pack: EvidencePack,
    *,
    organization_id: str,
    project_id: str,
) -> tuple[AssistantStructuredAnswer, list[AssistantCitationRecord], list[str]]:
    """Verify every cited evidence ID against the bounded permitted EvidencePack.

    Enforces:
    - Cited IDs must resolve strictly to an authorized EvidenceItem in the current org/project.
    - Fabricated, cross-tenant, or non-pack IDs are stripped and recorded in `rejected_ids`.
    - Claim-level `semantic_support_assessed` remains False unless human-reviewed records exist.
    - Superseded/unresolved/AI-interpretation distinctions are never flattened into verified facts.
    """
    pack_by_id: dict[str, EvidenceItem] = {item.evidence_id: item for item in pack.items}
    pack_by_record_id: dict[str, EvidenceItem] = {item.record_id: item for item in pack.items}

    rejected_ids: list[str] = []
    valid_items_map: dict[str, EvidenceItem] = {}

    def _resolve_item(candidate_id: str) -> EvidenceItem | None:
        item = pack_by_id.get(candidate_id) or pack_by_record_id.get(candidate_id)
        if item is None:
            return None
        if item.organization_id != organization_id or item.project_id != project_id:
            return None
        return item

    for cid in generated.cited_evidence_ids:
        resolved = _resolve_item(cid)
        if resolved is None:
            if cid not in rejected_ids:
                rejected_ids.append(cid)
            continue
        valid_items_map[resolved.evidence_id] = resolved

    validated_claims: list[AssistantClaimItem] = []
    for claim in generated.claims:
        claim_ev_ids: list[str] = []
        claim_rec_ids: list[str] = []
        linked_items: list[EvidenceItem] = []
        for raw_id in claim.evidence_ids:
            resolved = _resolve_item(raw_id)
            if resolved is None:
                if raw_id not in rejected_ids:
                    rejected_ids.append(raw_id)
                continue
            if resolved.evidence_id not in claim_ev_ids:
                claim_ev_ids.append(resolved.evidence_id)
            if resolved.record_id not in claim_rec_ids:
                claim_rec_ids.append(resolved.record_id)
            linked_items.append(resolved)
            valid_items_map[resolved.evidence_id] = resolved

        # Compute deterministic worst-case / honest support classification for this claim
        support = claim.support_classification
        if not linked_items:
            support = SupportClassification.INSUFFICIENT_EVIDENCE
        elif any(it.origin == "ai_generated_interpretation" for it in linked_items) and all(
            it.origin == "ai_generated_interpretation" for it in linked_items
        ):
            support = SupportClassification.AI_GENERATED_INTERPRETATION
        elif any(it.bucket == "conflict" or it.validation_status == "contradicted" for it in linked_items):
            support = SupportClassification.CONFLICTING_EVIDENCE
        elif any(it.superseded or it.bucket == "unresolved" or it.validation_status == "unresolved" for it in linked_items):
            support = SupportClassification.PARTIALLY_SUPPORTED

        validated_claims.append(
            AssistantClaimItem(
                claim_text=claim.claim_text,
                support_classification=support,
                evidence_ids=claim_ev_ids,
                citation_record_ids=claim_rec_ids,
                semantic_support_assessed=False,
            )
        )

    ordered_valid_items = sorted(valid_items_map.values(), key=lambda it: it.evidence_id)
    citations = [
        AssistantCitationRecord(
            evidence_id=it.evidence_id,
            record_type=it.record_type,
            record_id=it.record_id,
            title=it.title,
            origin=it.origin,
            validation_status=it.validation_status,
            review_status=it.review_status,
            superseded=it.superseded,
            source_id=it.source_id,
            chunk_id=it.chunk_id,
            document_id=it.document_id,
            document_version=it.document_version,
            location_label=it.location_label,
            excerpt=it.excerpt[:360],
            checksum_or_version=it.checksum_or_version,
        )
        for it in ordered_valid_items
    ]

    # Abstention & uncertainty policy enforcement
    abstained = generated.abstained
    abstention_reason = generated.abstention_reason
    uncertainty = generated.uncertainty_classification
    answer_text = generated.answer

    if not pack.items or (not citations and not abstained):
        abstained = True
        uncertainty = SupportClassification.INSUFFICIENT_EVIDENCE
        abstention_reason = abstention_reason or "No permitted verifiable project records supported this answer."
        answer_text = (
            "Insufficient evidence: No permitted project sources matched this question reliably. "
            "Verify that relevant documents have been uploaded, scanned, parsed, or recorded in technical decisions/tasks."
        )
        validated_claims = [
            AssistantClaimItem(
                claim_text="Insufficient permitted project evidence to answer reliably.",
                support_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
                evidence_ids=[],
                citation_record_ids=[],
                semantic_support_assessed=False,
            )
        ]
    elif rejected_ids and not citations:
        abstained = True
        uncertainty = SupportClassification.INSUFFICIENT_EVIDENCE
        abstention_reason = "All candidate citations failed deterministic provenance validation."
        answer_text = (
            "Insufficient evidence: Candidate citations could not be validated against permitted project records."
        )
    elif abstained:
        uncertainty = SupportClassification.INSUFFICIENT_EVIDENCE
    else:
        has_conflict_cit = any(
            it.bucket == "conflict" or it.validation_status == "contradicted" for it in ordered_valid_items
        )
        has_unresolved_cit = any(
            it.bucket == "unresolved" or it.validation_status == "unresolved" for it in ordered_valid_items
        )
        has_interp_only = bool(ordered_valid_items) and all(
            it.origin == "ai_generated_interpretation" for it in ordered_valid_items
        )
        has_partial_claim = any(
            c.support_classification
            in {SupportClassification.PARTIALLY_SUPPORTED, SupportClassification.INSUFFICIENT_EVIDENCE}
            for c in validated_claims
        )
        if has_conflict_cit or pack.has_contradictions:
            uncertainty = SupportClassification.CONFLICTING_EVIDENCE
        elif has_interp_only:
            uncertainty = SupportClassification.AI_GENERATED_INTERPRETATION
        elif has_unresolved_cit or has_partial_claim or len(citations) < len(generated.cited_evidence_ids):
            uncertainty = SupportClassification.PARTIALLY_SUPPORTED
        else:
            uncertainty = SupportClassification.DIRECTLY_SUPPORTED

    sanitized_answer = AssistantStructuredAnswer(
        answer=answer_text,
        claims=validated_claims,
        cited_evidence_ids=[c.evidence_id for c in citations if c.evidence_id],
        uncertainty_classification=uncertainty,
        abstained=abstained,
        abstention_reason=abstention_reason,
        follow_up_questions=generated.follow_up_questions[:3],
    )
    return sanitized_answer, citations, rejected_ids


def build_uncertainty_note(
    uncertainty: SupportClassification,
    *,
    rejected_count: int = 0,
    has_superseded: bool = False,
) -> str:
    """Format an explicit human-readable uncertainty description matching UI vocabulary."""
    label = UNCERTAINTY_DESCRIPTIONS[uncertainty]
    extras: list[str] = []
    if uncertainty == SupportClassification.CONFLICTING_EVIDENCE:
        extras.append("Conflicting project records exist; inspect cited sources before deciding.")
    elif uncertainty == SupportClassification.AI_GENERATED_INTERPRETATION:
        extras.append("Derived solely from AI interpretations; requires member confirmation.")
    elif uncertainty == SupportClassification.PARTIALLY_SUPPORTED:
        extras.append("Some parts are supported while related records remain unresolved or missing.")
    elif uncertainty == SupportClassification.INSUFFICIENT_EVIDENCE:
        extras.append("Abstained because permitted project records are missing or unverified.")
    else:
        extras.append(
            "Grounded in cited project records; deterministic span checks do not establish logical correctness without human review."
        )
    if has_superseded:
        extras.append("Historical superseded records are labelled explicitly.")
    if rejected_count > 0:
        extras.append(f"Filtered {rejected_count} unverified citation reference(s).")
    return f"{label}: {' '.join(extras)}"
