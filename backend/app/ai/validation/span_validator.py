"""Deterministic evidence, provenance, and boundary validation for INHERIT Phase 0.

No AI model is invoked here. All checks are deterministic backend validations
that verify source existence, project isolation, verbatim span presence,
minimum meaningful span length, derived-claim provenance, contradiction
preservation, and handover reference integrity.

Important epistemic boundary (Spec v3.0 Section 12.3):
Finding a quoted substring in a source proves ONLY that the quotation exists in
that source version. It does NOT prove the semantic correctness of a claim or
conclusion.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.ai.schemas import (
    MIN_EVIDENCE_SPAN_CHARS,
    ClaimOrigin,
    ClaimType,
    DerivedClaim,
    ExtractedClaim,
    HandoverDraft,
    SourceRecord,
    TaskStatus,
    ValidationStatus,
    is_meaningful_evidence_span,
)

_TASK_ID_RE = re.compile(r"\b(TASK-\d+)\b")
_PARAM_NAME_RE = re.compile(r"\b([A-Z][A-Z0-9_]{3,})\b")
_PARAM_CURRENT_VALUE_RE = re.compile(
    r"\b([A-Z][A-Z0-9_]{3,})\s*(?:=|is|to)\s*(-?\d+(?:\.\d+)?)\b"
)
_WINDOW_RE = re.compile(
    r"(retention window)\s+(?:of|is)\s+(\d+)\s*(hours?|hrs?|days?|minutes?|mins?)",
    re.IGNORECASE,
)


class ValidationResult(BaseModel):
    """Structured outcome of a deterministic claim validation check."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    is_valid: bool
    resulting_status: ValidationStatus
    source_exists: bool = False
    project_ownership_valid: bool = False
    exact_text_exists: bool = False
    structurally_valid: bool = False
    contradiction_exists: bool = False
    semantic_support_assessed: Literal[False] = False
    semantic_correctness_proven: Literal[False] = False
    requires_human_review: bool = True
    failure_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    matched_source_ids: list[str] = Field(default_factory=list)
    unmatched_source_ids: list[str] = Field(default_factory=list)
    missing_source_ids: list[str] = Field(default_factory=list)
    cross_project_source_ids: list[str] = Field(default_factory=list)
    notes: str = ""


class HandoverValidationResult(BaseModel):
    """Structured validation outcome for a HandoverDraft."""

    model_config = ConfigDict(extra="forbid")

    is_valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ContradictionRecord(BaseModel):
    """Represents a preserved conflict between two claims without auto-resolving it."""

    model_config = ConfigDict(extra="forbid")

    claim_a_id: str
    claim_b_id: str
    reason: str
    claim_a_sources: list[str] = Field(default_factory=list)
    claim_b_sources: list[str] = Field(default_factory=list)


def index_sources(sources: Sequence[SourceRecord]) -> dict[str, SourceRecord]:
    """Index SourceRecord items by source_id while rejecting duplicate identifiers."""
    indexed: dict[str, SourceRecord] = {}
    for source in sources:
        if source.source_id in indexed:
            raise ValueError(
                f"Duplicate source_id detected: '{source.source_id}'."
            )
        indexed[source.source_id] = source
    return indexed


def index_claims(
    claims: Sequence[ExtractedClaim | DerivedClaim],
) -> dict[str, ExtractedClaim | DerivedClaim]:
    """Index claims by claim_id while rejecting duplicate identifiers."""
    indexed: dict[str, ExtractedClaim | DerivedClaim] = {}
    for claim in claims:
        if claim.claim_id in indexed:
            raise ValueError(f"Duplicate claim_id detected: '{claim.claim_id}'.")
        indexed[claim.claim_id] = claim
    return indexed


def validate_extracted_claim(
    claim: ExtractedClaim,
    sources_by_id: Mapping[str, SourceRecord],
    expected_project_id: str,
) -> ValidationResult:
    """Deterministically validate an extracted claim against project sources.

    Verifies:
    - The claim is not an AI interpretation masquerading as a verified direct fact.
    - Source IDs are non-empty, unique, non-blank, exist, and belong to ``expected_project_id``.
    - ``supporting_text`` meets minimum meaningful length and appears verbatim in
      EVERY referenced source in ``claim.source_ids``.
    - Contradicted claims remain flagged as contradicted.
    """
    if not expected_project_id or not expected_project_id.strip():
        raise ValueError("expected_project_id must be a non-empty string.")

    if claim.origin == ClaimOrigin.AI_GENERATED_INTERPRETATION:
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.REJECTED,
            failure_reasons=[
                "AI-generated interpretations cannot be validated as verified direct facts."
            ],
            requires_human_review=True,
            notes="Use DerivedClaim for AI-generated interpretations.",
        )

    if not claim.source_ids:
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.UNRESOLVED,
            failure_reasons=["Missing evidence: source_ids cannot be empty."],
            requires_human_review=True,
        )

    if len(set(claim.source_ids)) != len(claim.source_ids):
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.REJECTED,
            failure_reasons=["Duplicate source_ids are not permitted."],
            requires_human_review=True,
        )

    if not claim.supporting_text or not claim.supporting_text.strip():
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.UNRESOLVED,
            failure_reasons=["Missing evidence: supporting_text cannot be empty."],
            requires_human_review=True,
        )

    if not is_meaningful_evidence_span(claim.supporting_text):
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.UNRESOLVED,
            failure_reasons=[
                "Supporting text is too short or trivial to serve as reliable evidence "
                f"(minimum {MIN_EVIDENCE_SPAN_CHARS} chars)."
            ],
            requires_human_review=True,
        )

    missing_source_ids: list[str] = []
    cross_project_source_ids: list[str] = []
    project_sources: list[SourceRecord] = []
    failure_reasons: list[str] = []

    for source_id in claim.source_ids:
        if not source_id.strip():
            missing_source_ids.append(source_id)
            failure_reasons.append("Blank source_id is not permitted.")
            continue

        source = sources_by_id.get(source_id)
        if source is None:
            missing_source_ids.append(source_id)
            failure_reasons.append(f"Referenced source '{source_id}' does not exist.")
            continue

        if source.project_id != expected_project_id:
            cross_project_source_ids.append(source_id)
            failure_reasons.append(
                f"Cross-project source reference rejected: source '{source_id}' belongs "
                f"to project '{source.project_id}', expected '{expected_project_id}'."
            )
            continue

        project_sources.append(source)

    source_exists = len(missing_source_ids) == 0
    project_ownership_valid = source_exists and len(cross_project_source_ids) == 0

    if not project_ownership_valid:
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.REJECTED,
            source_exists=source_exists,
            project_ownership_valid=False,
            failure_reasons=failure_reasons,
            missing_source_ids=missing_source_ids,
            cross_project_source_ids=cross_project_source_ids,
            requires_human_review=True,
        )

    matched_source_ids = [
        source.source_id
        for source in project_sources
        if claim.supporting_text in source.content
    ]
    unmatched_source_ids = [
        source.source_id
        for source in project_sources
        if claim.supporting_text not in source.content
    ]

    if unmatched_source_ids:
        reason = (
            "Supporting text was not found verbatim in the referenced source(s)."
            if not matched_source_ids
            else (
                "Multi-source evidence mismatch: supporting_text was not found verbatim "
                f"in referenced source(s): {', '.join(unmatched_source_ids)}."
            )
        )
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.UNRESOLVED,
            source_exists=True,
            project_ownership_valid=True,
            exact_text_exists=False,
            structurally_valid=False,
            matched_source_ids=matched_source_ids,
            unmatched_source_ids=unmatched_source_ids,
            failure_reasons=[reason],
            requires_human_review=True,
        )

    if claim.validation_status == ValidationStatus.CONTRADICTED:
        return ValidationResult(
            claim_id=claim.claim_id,
            is_valid=False,
            resulting_status=ValidationStatus.CONTRADICTED,
            source_exists=True,
            project_ownership_valid=True,
            exact_text_exists=True,
            structurally_valid=True,
            contradiction_exists=True,
            matched_source_ids=matched_source_ids,
            failure_reasons=[
                "Claim conflicts with another project record and remains flagged as contradicted."
            ],
            requires_human_review=True,
            notes=(
                "Quotation exists in all referenced sources, but conflicting evidence "
                "requires human resolution before treating this claim as settled."
            ),
        )

    return ValidationResult(
        claim_id=claim.claim_id,
        is_valid=True,
        resulting_status=ValidationStatus.VERIFIED_AGAINST_SOURCE,
        source_exists=True,
        project_ownership_valid=True,
        exact_text_exists=True,
        structurally_valid=True,
        contradiction_exists=False,
        semantic_support_assessed=False,
        semantic_correctness_proven=False,
        matched_source_ids=matched_source_ids,
        requires_human_review=True,
        notes=(
            "Supporting span matched verbatim in all referenced source(s). "
            "Quotation existence does not prove semantic correctness."
        ),
    )


def validate_derived_claim(
    derived: DerivedClaim,
    known_facts_by_id: Mapping[str, ExtractedClaim],
    sources_by_id: Mapping[str, SourceRecord],
    expected_project_id: str,
) -> ValidationResult:
    """Deterministically validate a derived claim's provenance and uncertainty labeling.

    Verifies:
    - Origin remains explicitly ``ai_generated_interpretation``.
    - Validation status is never ``verified_against_source``.
    - Supporting fact IDs and source IDs are unique, exist, and belong to ``expected_project_id``.
    - Supporting facts are verified direct facts (flags rejected, unresolved, or contradicted
      supporting facts rather than silently treating them as sound bases).
    - Source IDs of supporting facts are represented in ``derived.supporting_source_ids``.
    """
    if not expected_project_id or not expected_project_id.strip():
        raise ValueError("expected_project_id must be a non-empty string.")

    failure_reasons: list[str] = []
    warnings: list[str] = []
    missing_source_ids: list[str] = []
    cross_project_source_ids: list[str] = []
    matched_source_ids: list[str] = []
    contradiction_exists = False
    has_unresolved_fact = False
    has_rejected_or_missing_fact = False

    if derived.origin != ClaimOrigin.AI_GENERATED_INTERPRETATION:
        failure_reasons.append(
            "Derived claim origin must be 'ai_generated_interpretation'."
        )

    if derived.validation_status == ValidationStatus.VERIFIED_AGAINST_SOURCE:
        failure_reasons.append(
            "Derived claims cannot be labeled 'verified_against_source'."
        )

    if not derived.supporting_fact_ids or len(set(derived.supporting_fact_ids)) != len(
        derived.supporting_fact_ids
    ):
        failure_reasons.append(
            "Derived claim must contain unique, non-empty supporting_fact_ids."
        )

    if not derived.supporting_source_ids or len(
        set(derived.supporting_source_ids)
    ) != len(derived.supporting_source_ids):
        failure_reasons.append(
            "Derived claim must contain unique, non-empty supporting_source_ids."
        )

    if not derived.derivation_description or not derived.derivation_description.strip():
        failure_reasons.append(
            "Derived claim must include a non-empty derivation_description."
        )

    for source_id in derived.supporting_source_ids:
        source = sources_by_id.get(source_id)
        if source is None:
            missing_source_ids.append(source_id)
            failure_reasons.append(f"Referenced source '{source_id}' does not exist.")
        elif source.project_id != expected_project_id:
            cross_project_source_ids.append(source_id)
            failure_reasons.append(
                f"Cross-project source reference rejected: source '{source_id}' belongs "
                f"to project '{source.project_id}', expected '{expected_project_id}'."
            )
        else:
            matched_source_ids.append(source_id)

    declared_sources = set(derived.supporting_source_ids)
    for fact_id in derived.supporting_fact_ids:
        fact = known_facts_by_id.get(fact_id)
        if fact is None:
            has_rejected_or_missing_fact = True
            failure_reasons.append(
                f"Referenced supporting fact '{fact_id}' does not exist."
            )
            continue

        if fact.validation_status == ValidationStatus.REJECTED:
            has_rejected_or_missing_fact = True
            failure_reasons.append(
                f"Supporting fact '{fact_id}' is rejected and cannot support a derived claim."
            )
        elif fact.validation_status == ValidationStatus.CONTRADICTED:
            contradiction_exists = True
            failure_reasons.append(
                f"Supporting fact '{fact_id}' is contradicted; derived claim cannot be "
                "accepted without resolving the underlying conflict."
            )
        elif fact.validation_status == ValidationStatus.UNRESOLVED:
            has_unresolved_fact = True
            failure_reasons.append(
                f"Supporting fact '{fact_id}' is unresolved and has not passed source verification."
            )

        for fact_source_id in fact.source_ids:
            fact_source = sources_by_id.get(fact_source_id)
            if fact_source is None:
                missing_source_ids.append(fact_source_id)
                failure_reasons.append(
                    f"Supporting fact '{fact_id}' references missing source '{fact_source_id}'."
                )
            elif fact_source.project_id != expected_project_id:
                cross_project_source_ids.append(fact_source_id)
                failure_reasons.append(
                    f"Supporting fact '{fact_id}' references cross-project source '{fact_source_id}'."
                )
            elif fact_source_id not in declared_sources:
                warnings.append(
                    f"Supporting fact '{fact_id}' cites source '{fact_source_id}' not listed "
                    "in derived.supporting_source_ids."
                )

    source_exists = len(missing_source_ids) == 0
    project_ownership_valid = source_exists and len(cross_project_source_ids) == 0

    if failure_reasons:
        if contradiction_exists and not has_rejected_or_missing_fact and project_ownership_valid:
            status = ValidationStatus.CONTRADICTED
        elif has_unresolved_fact and not has_rejected_or_missing_fact and project_ownership_valid:
            status = ValidationStatus.UNRESOLVED
        else:
            status = ValidationStatus.REJECTED

        return ValidationResult(
            claim_id=derived.claim_id,
            is_valid=False,
            resulting_status=status,
            source_exists=source_exists,
            project_ownership_valid=project_ownership_valid,
            exact_text_exists=False,
            structurally_valid=not has_rejected_or_missing_fact and project_ownership_valid,
            contradiction_exists=contradiction_exists,
            failure_reasons=failure_reasons,
            warnings=warnings,
            matched_source_ids=matched_source_ids,
            missing_source_ids=sorted(set(missing_source_ids)),
            cross_project_source_ids=sorted(set(cross_project_source_ids)),
            requires_human_review=True,
        )

    return ValidationResult(
        claim_id=derived.claim_id,
        is_valid=True,
        resulting_status=derived.validation_status,
        source_exists=True,
        project_ownership_valid=True,
        exact_text_exists=False,
        structurally_valid=True,
        contradiction_exists=False,
        semantic_support_assessed=False,
        semantic_correctness_proven=False,
        warnings=warnings,
        matched_source_ids=matched_source_ids,
        requires_human_review=True,
        notes=(
            "Derived claim provenance verified. Remains labeled as an "
            "ai_generated_interpretation requiring human review."
        ),
    )


def validate_handover_draft(
    draft: HandoverDraft,
    sources_by_id: Mapping[str, SourceRecord],
    expected_project_id: str,
    claims_by_id: Mapping[str, ExtractedClaim | DerivedClaim] | None = None,
) -> HandoverValidationResult:
    """Validate source, task, disposition, and claim references inside a HandoverDraft."""
    if not expected_project_id or not expected_project_id.strip():
        raise ValueError("expected_project_id must be a non-empty string.")

    errors: list[str] = []
    warnings: list[str] = []

    def _check_source(source_id: str, context: str) -> None:
        source = sources_by_id.get(source_id)
        if source is None:
            errors.append(f"{context}: referenced source '{source_id}' does not exist.")
        elif source.project_id != expected_project_id:
            errors.append(
                f"{context}: cross-project source '{source_id}' belongs to "
                f"'{source.project_id}', expected '{expected_project_id}'."
            )

    declared_sources = set(draft.sources)
    for source_id in draft.sources:
        _check_source(source_id, "handover.sources")

    for resp in draft.responsibilities:
        for source_id in resp.supporting_source_ids:
            _check_source(source_id, f"responsibility '{resp.area}'")
            if source_id not in declared_sources:
                warnings.append(
                    f"responsibility '{resp.area}' cites '{source_id}' which is missing from handover.sources."
                )

    task_ids: set[str] = set()
    for task in draft.current_tasks:
        if task.task_id in task_ids:
            errors.append(f"Duplicate task_id '{task.task_id}' in current_tasks.")
        task_ids.add(task.task_id)
        _check_source(task.source_id, f"task '{task.task_id}'")
        if task.source_id not in declared_sources:
            warnings.append(
                f"task '{task.task_id}' cites '{task.source_id}' which is missing from handover.sources."
            )

    disposed_task_ids: set[str] = set()
    for disp in draft.task_dispositions:
        if disp.task_id in disposed_task_ids:
            errors.append(f"Duplicate task_disposition for task_id '{disp.task_id}'.")
        disposed_task_ids.add(disp.task_id)
        if disp.task_id not in task_ids:
            errors.append(
                f"task_disposition references unknown task_id '{disp.task_id}'."
            )

    missing_dispositions = sorted(task_ids - disposed_task_ids)
    if missing_dispositions:
        warnings.append(
            f"Tasks missing handover disposition: {', '.join(missing_dispositions)}."
        )

    if claims_by_id is not None:
        for claim_id in draft.supporting_claim_ids:
            claim = claims_by_id.get(claim_id)
            if claim is None:
                errors.append(
                    f"handover.supporting_claim_ids: referenced claim '{claim_id}' does not exist."
                )
            elif claim.validation_status == ValidationStatus.REJECTED:
                errors.append(
                    f"handover.supporting_claim_ids: claim '{claim_id}' is rejected."
                )

    return HandoverValidationResult(
        is_valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
    )


def identify_contradictory_claims(
    claims: Sequence[ExtractedClaim],
) -> list[ExtractedClaim]:
    """Return claims explicitly flagged as contradicted so conflicts remain visible."""
    return [
        claim
        for claim in claims
        if claim.validation_status == ValidationStatus.CONTRADICTED
        or claim.claim_type == ClaimType.CONTRADICTION
    ]


def _extract_retention_windows(text: str) -> list[tuple[str, str]]:
    """Extract normalized (duration_number, unit_stem) pairs for retention windows."""
    matches: list[tuple[str, str]] = []
    for _, num, unit in _WINDOW_RE.findall(text):
        norm_unit = unit.lower().rstrip("s")
        if norm_unit == "hr":
            norm_unit = "hour"
        elif norm_unit == "min":
            norm_unit = "minute"
        matches.append((num, norm_unit))
    return matches


def _extract_task_statuses(text: str) -> dict[str, set[str]]:
    """Extract conservative TASK-NNN -> {status} pairs when explicit TaskStatus tokens appear."""
    task_ids = _TASK_ID_RE.findall(text)
    if len(task_ids) != 1:
        return {}
    task_id = task_ids[0]
    lowered = text.lower()
    found_statuses: set[str] = set()
    for status in TaskStatus:
        if status.value in lowered or status.value.replace("_", " ") in lowered:
            found_statuses.add(status.value)
    if len(found_statuses) == 1:
        return {task_id: found_statuses}
    return {}


def detect_contradictions(
    claims: Sequence[ExtractedClaim],
) -> list[ContradictionRecord]:
    """Conservatively detect deterministic conflicts across extracted claims.

    Preserves both sides of every disagreement without auto-resolving either claim.
    Only compares explicit structured signals (retention windows with matching units,
    explicit task IDs with differing statuses, or identical parameter assignments) to
    avoid inventing contradictions from unrelated statements.
    """
    records: list[ContradictionRecord] = []
    seen_pairs: set[tuple[str, str]] = set()

    def _add_pair(a: ExtractedClaim, b: ExtractedClaim, reason: str) -> None:
        key = tuple(sorted((a.claim_id, b.claim_id)))
        if key in seen_pairs:
            return
        seen_pairs.add(key)
        records.append(
            ContradictionRecord(
                claim_a_id=a.claim_id,
                claim_b_id=b.claim_id,
                reason=reason,
                claim_a_sources=list(a.source_ids),
                claim_b_sources=list(b.source_ids),
            )
        )

    for idx, claim_a in enumerate(claims):
        text_a = f"{claim_a.claim} {claim_a.supporting_text}"
        windows_a = _extract_retention_windows(text_a)
        tasks_a = _extract_task_statuses(text_a)
        params_a = dict(_PARAM_CURRENT_VALUE_RE.findall(text_a))

        for claim_b in claims[idx + 1 :]:
            text_b = f"{claim_b.claim} {claim_b.supporting_text}"

            # 1. Retention window conflict (same unit, different numeric value)
            windows_b = _extract_retention_windows(text_b)
            for num_a, unit_a in windows_a:
                for num_b, unit_b in windows_b:
                    if unit_a == unit_b and num_a != num_b:
                        _add_pair(
                            claim_a,
                            claim_b,
                            f"Conflicting retention window values: {num_a} {unit_a} vs {num_b} {unit_b}.",
                        )

            # 2. Task status conflict on the same TASK-NNN identifier
            tasks_b = _extract_task_statuses(text_b)
            for task_id in set(tasks_a) & set(tasks_b):
                if tasks_a[task_id] != tasks_b[task_id]:
                    _add_pair(
                        claim_a,
                        claim_b,
                        f"Conflicting status assertions for {task_id}: "
                        f"{sorted(tasks_a[task_id])} vs {sorted(tasks_b[task_id])}.",
                    )

            # 3. Direct parameter assignment conflict (e.g., PARAM = X vs PARAM = Y)
            params_b = dict(_PARAM_CURRENT_VALUE_RE.findall(text_b))
            for param_name in set(params_a) & set(params_b):
                if params_a[param_name] != params_b[param_name]:
                    _add_pair(
                        claim_a,
                        claim_b,
                        f"Conflicting values for {param_name}: "
                        f"{params_a[param_name]} vs {params_b[param_name]}.",
                    )

    return records
