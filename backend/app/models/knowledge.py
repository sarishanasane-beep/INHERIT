"""ORM models for documents, sources, knowledge records, decisions, open questions, Code Map, and member cards."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import (
    Base,
    OrganizationOwnedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class Document(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Logical document entity tracking versions and safe storage metadata."""

    __tablename__ = "documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), default="technical_doc", nullable=False)
    uploaded_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    processing_status: Mapped[str] = mapped_column(String(32), default="processed", nullable=False)
    parse_status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default="pending", nullable=False
    )
    extraction_status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default="pending", nullable=False
    )
    parser_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    ingestion_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    scan_status: Mapped[str] = mapped_column(
        String(32), default="clean", server_default="clean", nullable=False
    )
    scan_engine: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scan_signature: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scan_checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scan_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Immutable version snapshot of an uploaded project document."""

    __tablename__ = "document_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("document_id", "version_number", name="uq_doc_version"),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    parser_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    chunker_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parse_status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default="pending", nullable=False
    )
    extraction_status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default="pending", nullable=False
    )
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    ingestion_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    parsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    scan_status: Mapped[str] = mapped_column(
        String(32), default="clean", server_default="clean", nullable=False
    )
    scan_engine: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scan_signature: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scan_checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scan_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourceRecordModel(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Unified source registry entry supporting deterministic span provenance."""

    __tablename__ = "source_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(String(64), default="1.0", nullable=False)
    origin: Mapped[str] = mapped_column(String(48), default="observed_in_record", nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    access_scope: Mapped[str] = mapped_column(String(40), default="project", nullable=False)
    processing_status: Mapped[str] = mapped_column(String(32), default="ready", nullable=False)
    parser_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    chunker_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    content_checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)


class SourceChunk(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Deterministic bounded chunk retaining full source, page, section, and offset provenance."""

    __tablename__ = "source_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "source_id", "chunker_version", "chunk_index", name="uq_source_chunk_version_index"
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    document_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    row_range: Mapped[str | None] = mapped_column(String(120), nullable=True)
    start_char: Mapped[int] = mapped_column(Integer, nullable=False)
    end_char: Mapped[int] = mapped_column(Integer, nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    chunker_version: Mapped[str] = mapped_column(String(32), nullable=False)


class KnowledgeFact(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Structured knowledge claim with separated origin, validation, and review state."""

    __tablename__ = "knowledge_facts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    record_kind: Mapped[str] = mapped_column(
        String(24), default="extracted", nullable=False
    )  # extracted | derived
    claim_type: Mapped[str] = mapped_column(String(48), nullable=False)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(48), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(48), default="unresolved", nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    source_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    supporting_fact_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    supporting_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    derivation_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    semantic_support_assessed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    superseded_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    chunk_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_chunks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    location_label: Mapped[str | None] = mapped_column(String(160), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    contradicts_fact_ids_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )


class CorrectionRequest(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Auditable user correction request for a knowledge record (never erases history)."""

    __tablename__ = "correction_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    fact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_facts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    original_claim_snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_correction: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class TechnicalDecision(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Architectural or technical decision record (Spec Section 16)."""

    __tablename__ = "technical_decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    context: Mapped[str] = mapped_column(Text, nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    alternatives_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    chosen_solution: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    consequences: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="proposed", nullable=False)
    author_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    supporting_source_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class OpenQuestion(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Unresolved project question using simplified statuses: open | in_progress | resolved | closed."""

    __tablename__ = "open_questions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    question: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    priority: Mapped[str] = mapped_column(String(32), default="medium", nullable=False)
    assigned_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolution_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    supporting_source_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class CodeComponent(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Code Map component node maintained manually or via verified public repo scan."""

    __tablename__ = "code_components"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    component_type: Mapped[str] = mapped_column(String(64), nullable=False)
    repo_path: Mapped[str] = mapped_column(String(400), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    owner_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    project_repository_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    evidence_source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32), default="manual", server_default="manual", nullable=False
    )  # manual | verified | suggested
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", nullable=False)


class CodeRelationship(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Explicitly sourced architectural dependency between two CodeComponents."""

    __tablename__ = "code_relationships"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_component_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("code_components.id", ondelete="CASCADE"), nullable=False
    )
    target_component_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("code_components.id", ondelete="CASCADE"), nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    project_repository_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=1.0, server_default="1.0", nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), default="manual", server_default="manual", nullable=False
    )  # manual | confirmed | suggested | rejected
    evidence_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)


class MemberKnowledgeCard(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Evidence-backed continuity summary of a member's project responsibilities."""

    __tablename__ = "member_knowledge_cards"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("project_id", "user_id", name="uq_member_card_project_user"),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    responsibilities_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    owned_components_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    open_work_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    supporting_source_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    dispute_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    card_payload_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ProjectRisk(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Deterministic, evidence-backed knowledge-continuity risk record."""

    __tablename__ = "project_risks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_project_risks_org_project",
        ),
        UniqueConstraint(
            "organization_id",
            "project_id",
            "risk_key",
            name="uq_project_risk_key",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    risk_key: Mapped[str] = mapped_column(String(200), nullable=False)
    risk_category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    risk_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False, index=True)
    evidence_strength: Mapped[str] = mapped_column(String(32), default="explicit", nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    affected_entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    affected_entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    affected_entity_label: Mapped[str] = mapped_column(String(300), nullable=False)
    evidence_refs_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    rule_version: Mapped[str] = mapped_column(
        String(32), default="risk-engine-v1", server_default="risk-engine-v1", nullable=False
    )
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProjectRecommendation(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Evidence-backed recommendation derived from deterministic project risks."""

    __tablename__ = "project_recommendations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_project_recommendations_org_project",
        ),
        UniqueConstraint(
            "organization_id",
            "project_id",
            "recommendation_key",
            name="uq_project_recommendation_key",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    recommendation_key: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    priority: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_action: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_risk_ids_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    evidence_refs_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    affected_entities_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    evidence_strength: Mapped[str] = mapped_column(String(32), default="explicit", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False, index=True)
    generation_mode: Mapped[str] = mapped_column(
        String(32), default="deterministic", server_default="deterministic", nullable=False
    )
    invalidation_condition: Mapped[str] = mapped_column(
        String(300), default="underlying_risk_resolved", nullable=False
    )
    acted_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProactiveAlert(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Recipient-scoped proactive continuity alert with lifecycle and idempotency."""

    __tablename__ = "proactive_alerts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_proactive_alerts_org_project",
        ),
        UniqueConstraint(
            "organization_id",
            "recipient_user_id",
            "idempotency_key",
            name="uq_proactive_alert_idem",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    recipient_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    risk_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("project_risks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trigger_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="new", nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    resolution_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
