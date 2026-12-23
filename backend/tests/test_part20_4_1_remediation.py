"""Part 20.4.1 remediation regression tests for A4 (DOCX tables), C1 (output budget), and citation-support eval."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from docx import Document as DocxDocument

from backend.app.ai.assistant.citation_eval import evaluate_claim_citation_support
from backend.app.ai.assistant.planner import build_retrieval_plan
from backend.app.ai.assistant.schemas import (
    AssistantStructuredAnswer,
    EvidenceItem,
    EvidencePack,
    SupportClassification,
)
from backend.app.ai.assistant.validator import validate_assistant_answer
from backend.app.ai.prompts.templates import ASSISTANT_PROMPT_VERSION, build_assistant_prompt
from backend.app.ai.providers.base import AIProviderError, AIRequest
from backend.app.ai.providers.bharatcode_dev import BharatCodeDevProvider
from backend.app.core.config import Settings
from backend.app.ingestion.parsers import parse_docx_bytes


def _build_synthetic_docx_with_table_between_sections() -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("46. DECISIONS ALREADY ESTABLISHED")
    doc.add_paragraph("The following decisions form the current baseline.")
    table = doc.add_table(rows=3, cols=2)
    table.rows[0].cells[0].text = "Decision"
    table.rows[0].cells[1].text = "Baseline"
    table.rows[1].cells[0].text = "Architecture"
    table.rows[1].cells[1].text = "Modular monolith plus background worker"
    table.rows[2].cells[0].text = "Frontend"
    table.rows[2].cells[1].text = "React, TypeScript, Vite, Tailwind"
    doc.add_paragraph("47. DECISIONS REQUIRING VERIFICATION")
    doc.add_paragraph("This trailing section must not absorb Section 46 table rows.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_a4_docx_table_stays_in_owning_section_with_header_context() -> None:
    parsed = parse_docx_bytes(_build_synthetic_docx_with_table_between_sections())
    assert parsed.parse_status == "parsed"

    sec_46 = [s for s in parsed.segments if s.section_title == "46. DECISIONS ALREADY ESTABLISHED"]
    sec_47 = [s for s in parsed.segments if s.section_title == "47. DECISIONS REQUIRING VERIFICATION"]
    assert len(sec_46) == 1
    assert len(sec_47) == 1

    assert "Table 1 Header: Decision | Baseline" in sec_46[0].text
    assert "Table 1 Row 2: Decision=Architecture | Baseline=Modular monolith plus background worker" in sec_46[0].text
    assert "Table 1 Row 3: Decision=Frontend | Baseline=React, TypeScript, Vite, Tailwind" in sec_46[0].text
    # Ensure table content did NOT leak into trailing section 47
    assert "Modular monolith" not in sec_47[0].text
    assert "Table 1" not in sec_47[0].text


def test_a4_real_inherit_spec_docx_keeps_section_46_table_attached() -> None:
    spec_path = Path(__file__).resolve().parents[2] / "docs" / "product" / "INHERIT.docx"
    if not spec_path.exists():
        pytest.skip("INHERIT.docx fixture not present.")

    parsed = parse_docx_bytes(spec_path.read_bytes())
    assert parsed.parse_status == "parsed"

    sec_46 = [s for s in parsed.segments if s.section_title and "46. DECISIONS ALREADY ESTABLISHED" in s.section_title]
    assert sec_46, "Section 46 heading segment not found in INHERIT.docx"
    combined = "\n".join(s.text for s in sec_46)
    assert "Table 2 Header: Decision | Baseline" in combined
    assert "Decision=Architecture | Baseline=Modular monolith plus background worker" in combined
    assert "Decision=Frontend | Baseline=React, TypeScript, Vite, Tailwind" in combined


def test_c1_prompt_omits_boilerplate_and_compact_json_validates() -> None:
    assert ASSISTANT_PROMPT_VERSION == "v2.2-assistant"
    sys_prompt, _ = build_assistant_prompt(
        question="How do Section 25 and Section 30 connect?",
        context_blocks=["[ev_1 | type=source]\nTitle: Spec\nExcerpt: 25. AI FEASIBILITY SPIKE"],
        intent="project_overview",
    )
    assert "at most 5 concise" in sys_prompt
    assert "at most 2 concise" in sys_prompt
    assert '"citation_record_ids": []' not in sys_prompt
    assert '"semantic_support_assessed": false' not in sys_prompt

    # Compact provider JSON omitting server-populated fields validates cleanly
    compact = AssistantStructuredAnswer.model_validate(
        {
            "answer": "Section 25 validates the AI approach used by Section 30 [ev_1].",
            "claims": [
                {
                    "claim_text": "Section 25 informs Section 30.",
                    "support_classification": "directly_supported",
                    "evidence_ids": ["ev_1"],
                }
            ],
            "cited_evidence_ids": ["ev_1"],
            "uncertainty_classification": "directly_supported",
            "abstained": False,
            "abstention_reason": None,
            "follow_up_questions": ["What are the Section 25 exit criteria?"],
        }
    )
    pack = EvidencePack(
        organization_id="org-1",
        project_id="proj-1",
        plan=build_retrieval_plan("Section 25 and Section 30"),
        items=[
            EvidenceItem(
                evidence_id="ev_1",
                organization_id="org-1",
                project_id="proj-1",
                record_type="source",
                record_id="src-1",
                source_id="src-1",
                chunk_id="ch-48",
                title="INHERIT Spec v3.0",
                excerpt="25. AI FEASIBILITY SPIKE",
            )
        ],
        has_missing_evidence=False,
    )
    validated, citations, rejected = validate_assistant_answer(
        compact,
        pack,
        organization_id="org-1",
        project_id="proj-1",
    )
    assert rejected == []
    assert len(citations) == 1
    assert validated.claims[0].citation_record_ids == ["src-1"]
    assert validated.claims[0].semantic_support_assessed is False


@pytest.mark.anyio
@pytest.mark.parametrize(
    "raw_content",
    [
        '{"answer": "Truncated cross-section answer',
        "",
    ],
)
async def test_c1_output_budget_exhausted_detected_for_truncated_and_empty_length_responses(
    raw_content: str,
) -> None:
    settings = Settings(
        inherit_env="test",
        allow_dev_ai_provider=True,
        bharatcode_api_key="test-key-placeholder-not-real",
        bharatcode_base_url="https://example.invalid/v1",
        bharatcode_model="glm-5.3-flash",
    )
    provider = BharatCodeDevProvider(settings)
    fake_resp = httpx.Response(
        status_code=200,
        json={
            "choices": [
                {
                    "message": {"role": "assistant", "content": raw_content},
                    "finish_reason": "length",
                }
            ],
            "usage": {"prompt_tokens": 1800, "completion_tokens": 3072},
        },
        headers={"x-request-id": "req-length-test"},
    )
    mock_client = AsyncMock()
    mock_client.post.return_value = fake_resp
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_client
    mock_cm.__aexit__.return_value = False

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", return_value=mock_cm):
        with pytest.raises(AIProviderError) as exc_info:
            await provider.generate_structured(
                AIRequest(system_prompt="sys", user_prompt="user"),
                AssistantStructuredAnswer,
            )

    assert exc_info.value.error_category == "output_budget_exhausted"
    assert exc_info.value.request_id == "req-length-test"


def test_citation_support_evaluation_distinguishes_identity_span_quote_and_semantics() -> None:
    pack = EvidencePack(
        organization_id="org-1",
        project_id="proj-1",
        plan=build_retrieval_plan("Section 46 baseline"),
        items=[
            EvidenceItem(
                evidence_id="ev_1",
                organization_id="org-1",
                project_id="proj-1",
                record_type="source",
                record_id="src-spec",
                source_id="src-spec",
                chunk_id="ch-87",
                title="INHERIT Spec v3.0",
                excerpt="Decision=Architecture | Baseline=Modular monolith plus background worker",
            ),
            EvidenceItem(
                evidence_id="ev_other",
                organization_id="org-other",
                project_id="proj-other",
                record_type="source",
                record_id="src-other",
                source_id="src-other",
                chunk_id="ch-x",
                title="Other Tenant Spec",
                excerpt="Secret cross-tenant text",
            ),
        ],
        has_missing_evidence=False,
    )

    # 1. Exact quote matched, but semantic support MUST remain pending_human_review
    exact = evaluate_claim_citation_support(
        claim_text="INHERIT uses a modular monolith with a background worker.",
        referenced_evidence_ids=["ev_1"],
        expected_support_classification=SupportClassification.DIRECTLY_SUPPORTED,
        pack=pack,
        organization_id="org-1",
        project_id="proj-1",
        quoted_span="Modular monolith plus background worker",
    )
    assert exact.citation_identity_valid is True
    assert exact.source_span_exists is True
    assert exact.exact_quotation_supported is True
    assert exact.actual_assessment == "exact_quote_matched_semantic_pending"
    assert exact.semantic_support_status == "pending_human_review"
    assert exact.semantic_support_verified is False

    # 2. Missing quote flagged clearly
    missing_quote = evaluate_claim_citation_support(
        claim_text="INHERIT uses microservices.",
        referenced_evidence_ids=["ev_1"],
        expected_support_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
        pack=pack,
        organization_id="org-1",
        project_id="proj-1",
        quoted_span="Kubernetes microservices mesh",
    )
    assert missing_quote.citation_identity_valid is True
    assert missing_quote.exact_quotation_supported is False
    assert missing_quote.actual_assessment == "exact_quote_missing_in_evidence"
    assert missing_quote.semantic_support_verified is False

    # 3. Overextended claim mixing valid and cross-tenant ID
    overext = evaluate_claim_citation_support(
        claim_text="Combined claim.",
        referenced_evidence_ids=["ev_1", "ev_other"],
        expected_support_classification=SupportClassification.PARTIALLY_SUPPORTED,
        pack=pack,
        organization_id="org-1",
        project_id="proj-1",
    )
    assert overext.citation_identity_valid is False
    assert overext.invalid_evidence_ids == ["ev_other"]
    assert overext.actual_assessment == "overextended_partial_invalid_evidence"
    assert overext.semantic_support_verified is False

    # 4. Unsupported claim with only invalid reference
    unsupported = evaluate_claim_citation_support(
        claim_text="Monthly revenue is $1M.",
        referenced_evidence_ids=["ev_missing"],
        expected_support_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
        pack=pack,
        organization_id="org-1",
        project_id="proj-1",
    )
    assert unsupported.citation_identity_valid is False
    assert unsupported.source_span_exists is False
    assert unsupported.actual_assessment == "unsupported_no_valid_evidence"
    assert unsupported.semantic_support_status == "not_applicable_invalid_citation"
    assert unsupported.semantic_support_verified is False
