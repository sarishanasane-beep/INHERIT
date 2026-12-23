"""Deterministic citation-support evaluation layer for INHERIT.

Explicitly separates five epistemic dimensions so string/ID checks are never
misrepresented as semantic entailment verification:
1. Citation identity validity (authorized EvidenceItem in the current org/project).
2. Source-span existence (anchored source_id / chunk_id and non-empty excerpt).
3. Exact quotation support (verbatim substring check when a quoted span is supplied).
4. Claim-to-evidence semantic support (marked ``pending_human_review``; never auto-verified).
5. Unsupported / overextended claim detection (missing or invalid references).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.ai.assistant.schemas import (
    EvidenceItem,
    EvidencePack,
    SupportClassification,
)


class CitationSupportEvaluationRecord(BaseModel):
    """Reviewable per-claim evaluation record distinguishing identity, span, quote, and semantics."""

    model_config = ConfigDict(extra="forbid")

    claim_text: str = Field(..., min_length=1)
    referenced_evidence_ids: list[str] = Field(default_factory=list)
    valid_evidence_ids: list[str] = Field(default_factory=list)
    invalid_evidence_ids: list[str] = Field(default_factory=list)
    expected_support_classification: SupportClassification
    actual_assessment: Literal[
        "identity_and_span_valid_semantic_pending",
        "exact_quote_matched_semantic_pending",
        "exact_quote_missing_in_evidence",
        "unsupported_no_valid_evidence",
        "overextended_partial_invalid_evidence",
    ]
    citation_identity_valid: bool
    source_span_exists: bool
    exact_quotation_supported: bool | None = None
    semantic_support_status: Literal[
        "pending_human_review",
        "not_applicable_invalid_citation",
    ]
    semantic_support_verified: Literal[False] = False
    reason: str


def evaluate_claim_citation_support(
    *,
    claim_text: str,
    referenced_evidence_ids: list[str],
    expected_support_classification: SupportClassification,
    pack: EvidencePack,
    organization_id: str,
    project_id: str,
    quoted_span: str | None = None,
) -> CitationSupportEvaluationRecord:
    """Deterministically evaluate citation identity, span anchor, and optional exact quote.

    Never claims semantic entailment correctness. Whenever valid evidence exists,
    ``semantic_support_status`` remains ``pending_human_review`` and
    ``semantic_support_verified`` is always ``False``.
    """
    pack_by_id: dict[str, EvidenceItem] = {item.evidence_id: item for item in pack.items}
    valid_items: list[EvidenceItem] = []
    valid_ids: list[str] = []
    invalid_ids: list[str] = []

    for ref_id in referenced_evidence_ids:
        item = pack_by_id.get(ref_id)
        if item is None or item.organization_id != organization_id or item.project_id != project_id:
            invalid_ids.append(ref_id)
            continue
        if item.evidence_id not in valid_ids:
            valid_ids.append(item.evidence_id)
            valid_items.append(item)

    if not valid_items:
        return CitationSupportEvaluationRecord(
            claim_text=claim_text,
            referenced_evidence_ids=list(referenced_evidence_ids),
            valid_evidence_ids=[],
            invalid_evidence_ids=invalid_ids,
            expected_support_classification=expected_support_classification,
            actual_assessment="unsupported_no_valid_evidence",
            citation_identity_valid=False,
            source_span_exists=False,
            exact_quotation_supported=False if quoted_span else None,
            semantic_support_status="not_applicable_invalid_citation",
            semantic_support_verified=False,
            reason=(
                "No valid authorized evidence IDs matched the current organization/project pack; "
                "claim is unsupported by permitted citations."
            ),
        )

    source_span_exists = all(
        bool(it.source_id or it.chunk_id or it.record_id) and bool(it.excerpt.strip())
        for it in valid_items
    )

    quote_supported: bool | None = None
    if quoted_span is not None and quoted_span.strip():
        needle = quoted_span.strip()
        quote_supported = any(needle in it.excerpt for it in valid_items)

    if invalid_ids:
        assessment: Literal[
            "identity_and_span_valid_semantic_pending",
            "exact_quote_matched_semantic_pending",
            "exact_quote_missing_in_evidence",
            "unsupported_no_valid_evidence",
            "overextended_partial_invalid_evidence",
        ] = "overextended_partial_invalid_evidence"
        reason = (
            f"Valid citation(s) found ({', '.join(valid_ids)}), but invalid/unauthorized "
            f"reference(s) ({', '.join(invalid_ids)}) were rejected. Semantic support requires human review."
        )
    elif quote_supported is False:
        assessment = "exact_quote_missing_in_evidence"
        reason = (
            "Citation identity and source span exist, but the supplied quoted span was not found "
            "verbatim in the referenced excerpt(s). Semantic support requires human review."
        )
    elif quote_supported is True:
        assessment = "exact_quote_matched_semantic_pending"
        reason = (
            "Citation identity, source span, and verbatim quotation matched. "
            "Exact quotation match does NOT prove semantic entailment; human review is pending."
        )
    else:
        assessment = "identity_and_span_valid_semantic_pending"
        reason = (
            "Citation identity and source span are valid in the authorized EvidencePack. "
            "Claim-to-evidence semantic support has not been verified and requires human review."
        )

    return CitationSupportEvaluationRecord(
        claim_text=claim_text,
        referenced_evidence_ids=list(referenced_evidence_ids),
        valid_evidence_ids=valid_ids,
        invalid_evidence_ids=invalid_ids,
        expected_support_classification=expected_support_classification,
        actual_assessment=assessment,
        citation_identity_valid=not invalid_ids,
        source_span_exists=source_span_exists,
        exact_quotation_supported=quote_supported,
        semantic_support_status="pending_human_review",
        semantic_support_verified=False,
        reason=reason,
    )
