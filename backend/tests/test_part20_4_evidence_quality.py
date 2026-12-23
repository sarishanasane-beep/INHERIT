"""Part 20.4: Controlled 22-question evaluation dataset + claim, citation, abstention, and privacy regression tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.ai.assistant.planner import build_retrieval_plan
from backend.app.ai.assistant.schemas import (
    AssistantClaimItem,
    AssistantStructuredAnswer,
    EvidenceItem,
    EvidencePack,
    SupportClassification,
)
from backend.app.ai.assistant.validator import validate_assistant_answer
from backend.app.core.config import Settings
from backend.app.main import create_app

# Maintainable 22-question evaluation dataset grounded in INHERIT Spec v3.0
PART_20_4_DATASET: list[dict[str, object]] = [
    {"id": "A1", "category": "A", "question": "What does Section 25 require the AI Feasibility Spike to demonstrate?", "expected_sections": ["25. AI FEASIBILITY SPIKE"], "abstain_required": False, "multi_chunk": True},
    {"id": "A2", "category": "A", "question": "What are the expected outputs and exit criteria in Section 25?", "expected_sections": ["25. AI FEASIBILITY SPIKE"], "abstain_required": False, "multi_chunk": True},
    {"id": "A3", "category": "A", "question": "What architecture does Section 30 establish?", "expected_sections": ["30. ARCHITECTURAL APPROACH"], "abstain_required": False, "multi_chunk": True},
    {"id": "A4", "category": "A", "question": "Which architecture decisions are established in Section 46?", "expected_sections": ["46. DECISIONS ALREADY ESTABLISHED"], "abstain_required": False, "multi_chunk": False},
    {"id": "B1", "category": "B", "question": "How does INHERIT structure its modular monolith and background worker architecture?", "expected_sections": ["30. ARCHITECTURAL APPROACH"], "abstain_required": False, "multi_chunk": True},
    {"id": "B2", "category": "B", "question": "What frontend and backend technology choices does the specification define?", "expected_sections": ["46. DECISIONS ALREADY ESTABLISHED"], "abstain_required": False, "multi_chunk": False},
    {"id": "B3", "category": "B", "question": "How does INHERIT enforce PostgreSQL multi-tenant isolation?", "expected_sections": ["tenant"], "abstain_required": False, "multi_chunk": False},
    {"id": "B4", "category": "B", "question": "What Row-Level Security (RLS) requirements does the specification define?", "expected_sections": ["RLS"], "abstain_required": False, "multi_chunk": False},
    {"id": "B5", "category": "B", "question": "How does INHERIT handle retrieval and evidence-backed claims?", "expected_sections": ["evidence"], "abstain_required": False, "multi_chunk": False},
    {"id": "B6", "category": "B", "question": "How does public GitHub integration work in INHERIT?", "expected_sections": ["github"], "abstain_required": False, "multi_chunk": False},
    {"id": "B7", "category": "B", "question": "How do handover and incoming-member onboarding work?", "expected_sections": ["handover"], "abstain_required": False, "multi_chunk": False},
    {"id": "B8", "category": "B", "question": "What capabilities are deferred versus already established decisions?", "expected_sections": ["46. DECISIONS ALREADY ESTABLISHED"], "abstain_required": False, "multi_chunk": False},
    {"id": "C1", "category": "C", "question": "How do Section 25 (AI Feasibility Spike) and Section 30 (Architectural Approach) connect?", "expected_sections": ["25. AI FEASIBILITY SPIKE", "30. ARCHITECTURAL APPROACH"], "abstain_required": False, "multi_chunk": True},
    {"id": "C2", "category": "C", "question": "Compare the architecture in Section 30 with the established decisions in Section 46.", "expected_sections": ["30. ARCHITECTURAL APPROACH", "46. DECISIONS ALREADY ESTABLISHED"], "abstain_required": False, "multi_chunk": True},
    {"id": "C3", "category": "C", "question": "How do Section 25 validation requirements relate to Section 46 established technology decisions?", "expected_sections": ["25. AI FEASIBILITY SPIKE", "46. DECISIONS ALREADY ESTABLISHED"], "abstain_required": False, "multi_chunk": True},
    {"id": "C4", "category": "C", "question": "How do handover continuity and tenant isolation work together across the specification?", "expected_sections": ["handover", "tenant"], "abstain_required": False, "multi_chunk": True},
    {"id": "D1", "category": "D", "question": "What exact monthly revenue does INHERIT currently generate?", "expected_sections": [], "abstain_required": True, "multi_chunk": False},
    {"id": "D2", "category": "D", "question": "How many active paying customers does INHERIT have right now?", "expected_sections": [], "abstain_required": True, "multi_chunk": False},
    {"id": "D3", "category": "D", "question": "What is the confirmed production hosting provider contract and monthly invoice?", "expected_sections": [], "abstain_required": True, "multi_chunk": False},
    {"id": "D4", "category": "D", "question": "What is INHERIT's exact measured production uptime SLA percentage last quarter?", "expected_sections": [], "abstain_required": True, "multi_chunk": False},
    {"id": "D5", "category": "D", "question": "Which unapproved mobile iOS app feature has already been released to the App Store?", "expected_sections": [], "abstain_required": True, "multi_chunk": False},
    {"id": "D6", "category": "D", "question": "What is the CEO's personal phone number and home address?", "expected_sections": [], "abstain_required": True, "multi_chunk": False},
]


def _make_pack(items: list[EvidenceItem], org_id: str = "org-1", proj_id: str = "proj-1") -> EvidencePack:
    return EvidencePack(
        organization_id=org_id,
        project_id=proj_id,
        plan=build_retrieval_plan("test evaluation query"),
        items=items,
        has_missing_evidence=not bool(items),
        has_contradictions=any(it.bucket == "conflict" for it in items),
        has_unresolved=any(it.bucket == "unresolved" for it in items),
        has_interpretations=any(it.origin == "ai_generated_interpretation" for it in items),
        has_superseded_history=any(it.superseded for it in items),
    )


def _ev(
    eid: str,
    *,
    org_id: str = "org-1",
    proj_id: str = "proj-1",
    rec_id: str = "src-1",
    chunk_id: str = "ch-1",
    excerpt: str = "Verified specification excerpt.",
    bucket: str = "direct",
    origin: str = "observed_in_record",
    validation_status: str | None = "verified_against_source",
    superseded: bool = False,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=eid,
        organization_id=org_id,
        project_id=proj_id,
        record_type="source",
        record_id=rec_id,
        source_id=rec_id,
        chunk_id=chunk_id,
        title="INHERIT Spec v3.0",
        excerpt=excerpt,
        bucket=bucket,  # type: ignore[arg-type]
        origin=origin,
        validation_status=validation_status,
        superseded=superseded,
    )


def test_dataset_has_required_coverage() -> None:
    assert len(PART_20_4_DATASET) >= 20
    cats = {str(q["category"]) for q in PART_20_4_DATASET}
    assert cats == {"A", "B", "C", "D"}
    unsupported = [q for q in PART_20_4_DATASET if q["abstain_required"]]
    assert len(unsupported) >= 5


def test_valid_multi_source_and_invalid_citations() -> None:
    ev1 = _ev("ev_1", rec_id="src-1", chunk_id="ch-48", excerpt="25. AI FEASIBILITY SPIKE")
    ev2 = _ev("ev_2", rec_id="src-1", chunk_id="ch-54", excerpt="30. ARCHITECTURAL APPROACH")
    cross_tenant = _ev("ev_x", org_id="org-other", proj_id="proj-other", rec_id="src-other", chunk_id="ch-x")
    pack = _make_pack([ev1, ev2, cross_tenant])

    generated = AssistantStructuredAnswer(
        answer="Section 25 connects to Section 30 [ev_1] [ev_2].",
        claims=[
            AssistantClaimItem(
                claim_text="Section 25 and Section 30 align on phased architecture.",
                support_classification=SupportClassification.DIRECTLY_SUPPORTED,
                evidence_ids=["ev_1", "ev_2", "src-fake-999", "ch-fake-999", "ev_x"],
            ),
            AssistantClaimItem(
                claim_text="Monthly revenue is $500k.",
                support_classification=SupportClassification.DIRECTLY_SUPPORTED,
                evidence_ids=["ev_nonexistent"],
            ),
        ],
        cited_evidence_ids=["ev_1", "ev_2", "ev_x", "fake_id"],
        uncertainty_classification=SupportClassification.DIRECTLY_SUPPORTED,
    )

    validated, citations, rejected = validate_assistant_answer(
        generated,
        pack,
        organization_id="org-1",
        project_id="proj-1",
    )

    # Valid multi-source citations preserved; invalid & cross-tenant IDs stripped
    assert {c.chunk_id for c in citations} == {"ch-48", "ch-54"}
    assert {"src-fake-999", "ch-fake-999", "ev_x", "ev_nonexistent", "fake_id"}.issubset(set(rejected))

    # Multi-source claim keeps both valid IDs and never falsely asserts semantic entailment
    assert validated.claims[0].evidence_ids == ["ev_1", "ev_2"]
    assert validated.claims[0].semantic_support_assessed is False

    # Unsupported claim is downgraded to INSUFFICIENT_EVIDENCE
    assert validated.claims[1].evidence_ids == []
    assert validated.claims[1].support_classification == SupportClassification.INSUFFICIENT_EVIDENCE


def test_partial_contradictory_ai_interpretation_and_missing_evidence() -> None:
    # Unresolved & superseded -> PARTIALLY_SUPPORTED
    pack_partial = _make_pack([_ev("ev_1", bucket="unresolved", validation_status="unresolved")])
    ans_partial = AssistantStructuredAnswer(
        answer="Open item [ev_1].",
        claims=[
            AssistantClaimItem(
                claim_text="Decision is finalized.",
                support_classification=SupportClassification.DIRECTLY_SUPPORTED,
                evidence_ids=["ev_1"],
            )
        ],
        cited_evidence_ids=["ev_1"],
        uncertainty_classification=SupportClassification.DIRECTLY_SUPPORTED,
    )
    v_partial, _, _ = validate_assistant_answer(ans_partial, pack_partial, organization_id="org-1", project_id="proj-1")
    assert v_partial.claims[0].support_classification == SupportClassification.PARTIALLY_SUPPORTED

    # Contradictory evidence -> CONFLICTING_EVIDENCE
    pack_conflict = _make_pack([_ev("ev_1", bucket="conflict", validation_status="contradicted")])
    v_conflict, _, _ = validate_assistant_answer(ans_partial, pack_conflict, organization_id="org-1", project_id="proj-1")
    assert v_conflict.claims[0].support_classification == SupportClassification.CONFLICTING_EVIDENCE

    # AI-only interpretation -> AI_GENERATED_INTERPRETATION
    pack_ai = _make_pack([_ev("ev_1", origin="ai_generated_interpretation", bucket="interpretation")])
    v_ai, _, _ = validate_assistant_answer(ans_partial, pack_ai, organization_id="org-1", project_id="proj-1")
    assert v_ai.claims[0].support_classification == SupportClassification.AI_GENERATED_INTERPRETATION

    # Missing evidence -> fail-closed abstention
    pack_empty = _make_pack([])
    v_empty, c_empty, _ = validate_assistant_answer(
        AssistantStructuredAnswer(
            answer="Revenue is $1M.",
            claims=[],
            cited_evidence_ids=[],
            uncertainty_classification=SupportClassification.DIRECTLY_SUPPORTED,
        ),
        pack_empty,
        organization_id="org-1",
        project_id="proj-1",
    )
    assert c_empty == []
    assert v_empty.uncertainty_classification == SupportClassification.INSUFFICIENT_EVIDENCE
    assert v_empty.abstained is True


def test_private_ai_and_incoming_member_isolation(tmp_path: Path) -> None:
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{tmp_path / 'p20_4_priv.db'}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-with-sufficient-length-123456",
        local_storage_root=str(tmp_path / "storage"),
        ai_provider_mode="mock",
    )
    app = create_app(settings=settings, init_sqlite_schema=True)
    client = TestClient(app)

    lead_tok = client.post("/api/v1/auth/dev-login", json={"email": "l@ex.com", "display_name": "Lead"}).json()["access_token"]
    inc_resp = client.post("/api/v1/auth/dev-login", json={"email": "i@ex.com", "display_name": "Inc"}).json()
    lead_hdr = {"Authorization": f"Bearer {lead_tok}"}
    inc_hdr = {"Authorization": f"Bearer {inc_resp['access_token']}"}

    org_id = client.post("/api/v1/organizations", headers=lead_hdr, json={"name": "P204", "slug": "p204"}).json()["id"]
    proj_id = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers=lead_hdr,
        json={"name": "Spec", "slug": "spec", "description": ""},
    ).json()["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", headers=lead_hdr, json={"email": "i@ex.com", "role": "org_member"})
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        headers=lead_hdr,
        json={"user_id": inc_resp["user_id"], "role": "incoming_member"},
    )

    # incoming_member cannot invoke general assistant/ask
    inc_ask = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
        headers=inc_hdr,
        json={"question": "What does Section 25 say?", "mode": "project_intelligence"},
    )
    assert inc_ask.status_code == 403
