"""Phase 0 deterministic validation spike runner for INHERIT.

Loads the synthetic seeded project fixture, validates all records against the
hardened Pydantic v2 knowledge schemas, runs deterministic source-span,
contradiction, derived-claim, and handover-reference checks, and exits non-zero
if any expected invariant fails.

Live BharatCode API calls are intentionally NOT implemented yet pending
verification of official API endpoints, auth headers, and commercial terms.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.ai.schemas import (  # noqa: E402
    ClaimOrigin,
    ClaimType,
    DerivedClaim,
    ExtractedClaim,
    HandoverDraft,
    SourceRecord,
    ValidationStatus,
)
from backend.app.ai.validation.span_validator import (  # noqa: E402
    detect_contradictions,
    identify_contradictory_claims,
    index_claims,
    index_sources,
    validate_derived_claim,
    validate_extracted_claim,
    validate_handover_draft,
)

FIXTURE_PATH = REPO_ROOT / "scripts" / "fixtures" / "seeded_project.json"


def run_phase0_checks(fixture_path: Path = FIXTURE_PATH) -> int:
    """Run deterministic Phase 0 schema and evidence checks against the seeded fixture."""
    load_dotenv(dotenv_path=REPO_ROOT / ".env")

    if not fixture_path.exists():
        print(f"[FAIL] Seeded fixture not found: {fixture_path}", file=sys.stderr)
        return 1

    raw_data = json.loads(fixture_path.read_text(encoding="utf-8"))
    project_id = raw_data["project_id"]

    sources = [SourceRecord.model_validate(item) for item in raw_data["sources"]]
    external_sources = [
        SourceRecord.model_validate(item) for item in raw_data.get("external_sources", [])
    ]
    sources_by_id = index_sources([*sources, *external_sources])

    extracted_claims = [
        ExtractedClaim.model_validate(item) for item in raw_data["extracted_claims"]
    ]
    derived_claims = [
        DerivedClaim.model_validate(item) for item in raw_data["derived_claims"]
    ]
    all_claims_by_id = index_claims([*extracted_claims, *derived_claims])
    handover_draft = HandoverDraft.model_validate(raw_data["handover_draft"])

    print(f"INHERIT Phase 0 Spike — Project: {raw_data['project_name']} ({project_id})")
    print(f"Loaded sources: {len(sources)} project, {len(external_sources)} external")
    print(f"Loaded extracted claims: {len(extracted_claims)}")
    print(f"Loaded derived claims: {len(derived_claims)}")
    print("-" * 72)

    errors: list[str] = []
    validated_facts_by_id: dict[str, ExtractedClaim] = {}

    for claim in extracted_claims:
        result = validate_extracted_claim(
            claim=claim,
            sources_by_id=sources_by_id,
            expected_project_id=project_id,
        )
        print(
            f"[Extracted] {claim.claim_id}: valid={result.is_valid} "
            f"status={result.resulting_status.value} "
            f"exact_text={result.exact_text_exists} "
            f"semantic_assessed={result.semantic_support_assessed}"
        )
        if claim.validation_status == ValidationStatus.CONTRADICTED:
            if (
                result.resulting_status != ValidationStatus.CONTRADICTED
                or result.is_valid
                or not result.contradiction_exists
            ):
                errors.append(
                    f"Contradicted claim '{claim.claim_id}' was not preserved as contradicted."
                )
        elif not result.is_valid:
            errors.append(
                f"Expected valid extracted claim '{claim.claim_id}' failed: {result.failure_reasons}"
            )
        else:
            validated_facts_by_id[claim.claim_id] = claim.model_copy(
                update={"validation_status": result.resulting_status}
            )

    contradictions = identify_contradictory_claims(extracted_claims)
    detected_pairs = detect_contradictions(extracted_claims)
    print(
        f"[Contradictions] Flagged={len(contradictions)} claim(s), "
        f"detected_pairs={len(detected_pairs)}"
    )
    if len(contradictions) < 2 or len(detected_pairs) < 1:
        errors.append(
            "Expected at least 2 contradicted claims and 1 detected conflict pair."
        )

    for derived in derived_claims:
        result = validate_derived_claim(
            derived=derived,
            known_facts_by_id=validated_facts_by_id,
            sources_by_id=sources_by_id,
            expected_project_id=project_id,
        )
        print(
            f"[Derived] {derived.claim_id}: valid={result.is_valid} "
            f"origin={derived.origin.value} status={result.resulting_status.value}"
        )
        if not result.is_valid or result.resulting_status == ValidationStatus.VERIFIED_AGAINST_SOURCE:
            errors.append(
                f"Derived claim '{derived.claim_id}' failed provenance check: {result.failure_reasons}"
            )

    for uq in raw_data.get("unanswerable_questions", []):
        uq_source = sources_by_id.get(uq["source_id"])
        if uq_source is None or uq_source.project_id != project_id:
            errors.append(
                f"Unanswerable question '{uq['question_id']}' references invalid source '{uq['source_id']}'."
            )

    # Negative deterministic boundary checks
    negative_cases = [
        (
            "Bad Span",
            ExtractedClaim(
                claim_id="neg_bad_span",
                claim="Fabricated latency guarantee.",
                claim_type=ClaimType.PROJECT_FACT,
                origin=ClaimOrigin.OBSERVED_IN_RECORD,
                source_ids=["src_overview_01"],
                supporting_text="Guaranteed sub-millisecond response SLA.",
                validation_status=ValidationStatus.UNRESOLVED,
            ),
            ValidationStatus.UNRESOLVED,
        ),
        (
            "Short Span",
            ExtractedClaim(
                claim_id="neg_short_span",
                claim="Trivial single character quote.",
                claim_type=ClaimType.PROJECT_FACT,
                origin=ClaimOrigin.OBSERVED_IN_RECORD,
                source_ids=["src_overview_01"],
                supporting_text=".",
                validation_status=ValidationStatus.UNRESOLVED,
            ),
            ValidationStatus.UNRESOLVED,
        ),
        (
            "Multi-Source Mismatch",
            ExtractedClaim(
                claim_id="neg_multi_mismatch",
                claim="Supported in only one of two cited sources.",
                claim_type=ClaimType.TECHNICAL_DECISION,
                origin=ClaimOrigin.OBSERVED_IN_RECORD,
                source_ids=["src_decision_01", "src_overview_01"],
                supporting_text=(
                    "Reject unverified batch payloads at the HTTP ingress layer with HTTP 400"
                ),
                validation_status=ValidationStatus.UNRESOLVED,
            ),
            ValidationStatus.UNRESOLVED,
        ),
        (
            "Cross-Project",
            ExtractedClaim(
                claim_id="neg_cross_project",
                claim="External project detail.",
                claim_type=ClaimType.PROJECT_FACT,
                origin=ClaimOrigin.OBSERVED_IN_RECORD,
                source_ids=["src_other_tenant_01"],
                supporting_text="Confidential roadmap for an unrelated organization project",
                validation_status=ValidationStatus.UNRESOLVED,
            ),
            ValidationStatus.REJECTED,
        ),
    ]

    for label, neg_claim, expected_status in negative_cases:
        neg_res = validate_extracted_claim(neg_claim, sources_by_id, project_id)
        print(
            f"[Negative: {label}] valid={neg_res.is_valid} "
            f"status={neg_res.resulting_status.value}"
        )
        if neg_res.is_valid or neg_res.resulting_status != expected_status:
            errors.append(
                f"Negative check '{label}' expected valid=False, status={expected_status.value}, "
                f"got valid={neg_res.is_valid}, status={neg_res.resulting_status.value}."
            )

    handover_result = validate_handover_draft(
        handover_draft,
        sources_by_id,
        project_id,
        claims_by_id=all_claims_by_id,
    )
    print(
        f"[Handover Draft] valid={handover_result.is_valid} "
        f"errors={len(handover_result.errors)} warnings={len(handover_result.warnings)}"
    )
    errors.extend(handover_result.errors)

    print("-" * 72)
    if errors:
        print("Phase 0 deterministic validation FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("Phase 0 deterministic validation PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_phase0_checks())
