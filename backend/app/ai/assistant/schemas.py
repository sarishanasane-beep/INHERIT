"""Strict Pydantic schemas for the INHERIT Assistant Orchestration & Evidence Pipeline."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class QueryIntent(str, Enum):
    """Deterministic project intelligence question categories."""

    PROJECT_OVERVIEW = "project_overview"
    TECHNICAL_DECISION = "technical_decision"
    WORK_PROGRESS = "work_progress"
    OPEN_QUESTIONS_RISKS = "open_questions_risks"
    KNOWLEDGE_CONTINUITY = "knowledge_continuity"
    GITHUB_CONTRIBUTION = "github_contribution"
    GENERAL_FACTUAL = "general_factual"


AssistantMode = Literal["general", "project_intelligence"]


class SupportClassification(str, Enum):
    """Descriptive evidence-grounding status without misleading numerical percentages."""

    DIRECTLY_SUPPORTED = "directly_supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    AI_GENERATED_INTERPRETATION = "ai_generated_interpretation"


UNCERTAINTY_DESCRIPTIONS: dict[SupportClassification, str] = {
    SupportClassification.DIRECTLY_SUPPORTED: "Supported by project evidence",
    SupportClassification.PARTIALLY_SUPPORTED: "Partially supported",
    SupportClassification.CONFLICTING_EVIDENCE: "Conflicting records",
    SupportClassification.INSUFFICIENT_EVIDENCE: "Insufficient evidence",
    SupportClassification.AI_GENERATED_INTERPRETATION: "AI interpretation requiring confirmation",
}


class RetrievalPlan(BaseModel):
    """Deterministic retrieval plan produced before querying permitted project stores."""

    model_config = ConfigDict(extra="forbid")

    raw_query: str = Field(..., min_length=1, max_length=4000)
    normalized_query: str = Field(..., min_length=1, max_length=4000)
    intent: QueryIntent
    tokens: list[str] = Field(default_factory=list)
    boosted_record_types: list[str] = Field(default_factory=list)
    include_superseded: bool = False
    include_private_user_ai: Literal[False] = False
    max_candidates: int = Field(default=18, ge=1, le=50)


class EvidenceItem(BaseModel):
    """Single authorized, provenance-anchored record inside a bounded EvidencePack."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(..., min_length=2, max_length=32)
    organization_id: str = Field(..., min_length=1, max_length=64)
    project_id: str = Field(..., min_length=1, max_length=64)
    record_type: str = Field(..., min_length=1, max_length=48)
    record_id: str = Field(..., min_length=1, max_length=64)
    source_id: str | None = Field(default=None, max_length=64)
    chunk_id: str | None = Field(default=None, max_length=64)
    document_id: str | None = Field(default=None, max_length=64)
    document_version: str | None = Field(default=None, max_length=64)
    title: str = Field(..., min_length=1, max_length=320)
    excerpt: str = Field(..., min_length=1, max_length=2000)
    location_label: str | None = Field(default=None, max_length=200)
    origin: str = Field(default="observed_in_record", max_length=64)
    validation_status: str | None = Field(default=None, max_length=64)
    review_status: str | None = Field(default=None, max_length=64)
    superseded: bool = False
    checksum_or_version: str | None = Field(default=None, max_length=128)
    contradicts_record_ids: list[str] = Field(default_factory=list)
    bucket: Literal["direct", "conflict", "unresolved", "interpretation", "historical"] = "direct"
    score: int = Field(default=1, ge=0)
    selection_reason: str = Field(default="keyword_match", max_length=160)


class ExcludedEvidenceNote(BaseModel):
    """Sanitized explanation why candidate records were excluded from an EvidencePack."""

    model_config = ConfigDict(extra="forbid")

    record_type: str = Field(..., min_length=1, max_length=48)
    record_id: str = Field(..., min_length=1, max_length=64)
    reason: Literal[
        "quarantined",
        "deleted",
        "superseded",
        "rejected",
        "tampered",
        "private_conversation",
        "unauthorized_handover",
        "duplicate",
        "budget_trimmed",
    ]


class EvidencePack(BaseModel):
    """Bounded, audited set of permitted project evidence passed to answer generation."""

    model_config = ConfigDict(extra="forbid")

    organization_id: str
    project_id: str
    plan: RetrievalPlan
    items: list[EvidenceItem] = Field(default_factory=list)
    excluded_notes: list[ExcludedEvidenceNote] = Field(default_factory=list)
    total_chars: int = Field(default=0, ge=0)
    max_chars: int = Field(default=6000, gt=0)
    has_direct_support: bool = False
    has_contradictions: bool = False
    has_unresolved: bool = False
    has_interpretations: bool = False
    has_superseded_history: bool = False
    has_missing_evidence: bool = True


class AssistantClaimItem(BaseModel):
    """Individual claim inside an assistant answer linked strictly to validated evidence IDs."""

    model_config = ConfigDict(extra="forbid")

    claim_text: str = Field(..., min_length=1, max_length=2000)
    support_classification: SupportClassification
    evidence_ids: list[str] = Field(default_factory=list)
    citation_record_ids: list[str] = Field(default_factory=list)
    semantic_support_assessed: Literal[False] = False

    @field_validator("claim_text")
    @classmethod
    def _non_blank_claim(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("claim_text cannot be blank.")
        return value.strip()


class AssistantCitationRecord(BaseModel):
    """Verified citation persisted on Message.citations_json and exposed in API/UI."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str | None = None
    record_type: str
    record_id: str
    title: str
    origin: str | None = None
    validation_status: str | None = None
    review_status: str | None = None
    superseded: bool = False
    source_id: str | None = None
    chunk_id: str | None = None
    document_id: str | None = None
    document_version: str | None = None
    location_label: str | None = None
    excerpt: str | None = None
    checksum_or_version: str | None = None


class AssistantStructuredAnswer(BaseModel):
    """Strict provider response contract validated before citation filtering and persistence."""

    model_config = ConfigDict(extra="forbid")

    answer: str = Field(..., min_length=1, max_length=12_000)
    claims: list[AssistantClaimItem] = Field(default_factory=list)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_classification: SupportClassification = SupportClassification.INSUFFICIENT_EVIDENCE
    abstained: bool = False
    abstention_reason: str | None = Field(default=None, max_length=500)
    follow_up_questions: list[str] = Field(default_factory=list, max_length=4)

    @field_validator("answer")
    @classmethod
    def _non_blank_answer(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("answer cannot be blank.")
        return value.strip()


class RetrievalDiagnostics(BaseModel):
    """Bounded diagnostics for authorized dev/test inspection and evaluation."""

    model_config = ConfigDict(extra="forbid")

    intent: QueryIntent
    tokens: list[str]
    selected_count: int
    excluded_count: int
    excluded_reasons: dict[str, int] = Field(default_factory=dict)
    total_context_chars: int
    has_direct_support: bool
    has_contradictions: bool
    has_unresolved: bool
    rejected_citation_ids: list[str] = Field(default_factory=list)
