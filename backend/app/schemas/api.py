"""Pydantic v2 API request and response contracts for INHERIT."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.ai.schemas import ClaimType, TaskDisposition, TaskStatus


class DevLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(..., min_length=3, max_length=320)
    display_name: str = Field(..., min_length=1, max_length=200)


class DevLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    display_name: str


class UserOut(BaseModel):
    id: str
    email: str
    display_name: str


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=200)
    slug: str = Field(..., min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")


class OrganizationOut(BaseModel):
    id: str
    name: str
    slug: str
    owner_user_id: str
    ai_daily_token_limit: int
    role: str | None = None


class OrganizationMemberAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(..., min_length=3, max_length=320)
    display_name: str | None = Field(default=None, max_length=200)
    role: Literal["org_owner", "org_admin", "org_member"] = "org_member"


class OrganizationMemberOut(BaseModel):
    id: str
    organization_id: str
    user_id: str
    email: str
    display_name: str
    role: str


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=200)
    slug: str = Field(..., min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = Field(default="", max_length=5000)
    goals: str = Field(default="", max_length=5000)
    tech_stack: str = Field(default="", max_length=500)


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    goals: str | None = Field(default=None, max_length=5000)
    tech_stack: str | None = Field(default=None, max_length=500)
    status: Literal["planning", "active", "paused", "completed", "archived"] | None = None


class ProjectOut(BaseModel):
    id: str
    organization_id: str
    name: str
    slug: str
    description: str
    goals: str
    tech_stack: str
    status: str
    repository_url: str | None
    role: str | None = None


class ProjectMemberAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(..., min_length=1, max_length=36)
    role: Literal["project_owner", "project_admin", "member", "viewer", "incoming_member"] = "member"


class ProjectMemberOut(BaseModel):
    id: str
    organization_id: str
    project_id: str
    user_id: str
    email: str
    display_name: str
    role: str


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=1, max_length=300)
    description: str = Field(default="", max_length=10_000)
    status: TaskStatus = TaskStatus.TO_DO
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    assignee_user_id: str | None = None
    due_date: datetime | None = None


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=10_000)
    status: TaskStatus | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    assignee_user_id: str | None = None
    due_date: datetime | None = None


class TaskDependencyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    depends_on_task_id: str = Field(..., min_length=1, max_length=36)


class TaskOut(BaseModel):
    id: str
    organization_id: str
    project_id: str
    title: str
    description: str
    status: str
    priority: str
    assignee_user_id: str | None
    creator_user_id: str
    due_date: datetime | None = None
    created_at: datetime
    updated_at: datetime


class TaskHistoryOut(BaseModel):
    id: str
    task_id: str
    actor_user_id: str
    field_name: str
    old_value: str | None
    new_value: str | None
    created_at: datetime


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=1, max_length=300)
    visibility: Literal["project_shared", "private_ai"] = "project_shared"


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(..., min_length=1, max_length=20_000)


class ConversationOut(BaseModel):
    id: str
    organization_id: str
    project_id: str
    title: str
    visibility: str
    owner_user_id: str
    created_at: datetime


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    author_user_id: str | None
    role: str
    content: str
    citations: list[dict] = Field(default_factory=list)
    uncertainty_note: str | None = None
    shared_to_project: bool = False
    uncertainty_classification: str | None = None
    uncertainty_label: str | None = None
    abstained: bool = False
    abstention_reason: str | None = None
    claims: list[dict] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    created_at: datetime


class DocumentOut(BaseModel):
    id: str
    organization_id: str
    project_id: str
    title: str
    description: str
    document_type: str
    current_version: int
    mime_type: str
    file_size: int
    checksum: str
    processing_status: str
    parse_status: str = "pending"
    extraction_status: str = "pending"
    parser_name: str | None = None
    parser_version: str | None = None
    chunk_count: int = 0
    ingestion_error: str | None = None
    scan_status: str = "clean"
    scan_engine: str | None = None
    latest_job_id: str | None = None
    created_at: datetime


class DocumentVersionOut(BaseModel):
    id: str
    version_number: int
    checksum: str
    file_size: int
    parse_status: str = "pending"
    extraction_status: str = "pending"
    parser_name: str | None = None
    parser_version: str | None = None
    chunker_version: str | None = None
    page_count: int | None = None
    chunk_count: int = 0
    ingestion_error: str | None = None
    scan_status: str = "clean"
    scan_engine: str | None = None
    created_at: datetime


class SourceChunkOut(BaseModel):
    id: str
    source_id: str
    document_id: str | None = None
    document_version_id: str | None = None
    chunk_index: int
    content: str
    content_checksum: str
    page_number: int | None = None
    section_title: str | None = None
    row_range: str | None = None
    start_char: int
    end_char: int
    token_estimate: int
    parser_version: str
    chunker_version: str
    created_at: datetime


class DocumentReprocessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_extract: bool = True
    force: bool = False
    run_async: bool = False


class BackgroundJobOut(BaseModel):
    id: str
    organization_id: str
    project_id: str | None = None
    job_type: str
    status: str
    attempt_count: int
    max_attempts: int
    idempotency_key: str | None = None
    error_category: str | None = None
    safe_error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class SignedDownloadOut(BaseModel):
    document_id: str
    version_number: int
    download_url: str
    expires_in_seconds: int


class DecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=1, max_length=300)
    context: str = Field(..., min_length=1, max_length=10_000)
    problem: str = Field(..., min_length=1, max_length=10_000)
    alternatives: list[str] = Field(default_factory=list)
    chosen_solution: str = Field(..., min_length=1, max_length=10_000)
    rationale: str = Field(..., min_length=1, max_length=10_000)
    consequences: str = Field(default="", max_length=10_000)
    status: Literal["proposed", "accepted", "rejected", "superseded", "under_review"] = "proposed"
    supporting_source_ids: list[str] = Field(default_factory=list)


class DecisionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=300)
    chosen_solution: str | None = Field(default=None, min_length=1, max_length=10_000)
    rationale: str | None = Field(default=None, min_length=1, max_length=10_000)
    consequences: str | None = Field(default=None, max_length=10_000)
    status: Literal["proposed", "accepted", "rejected", "superseded", "under_review"] | None = None


class DecisionOut(BaseModel):
    id: str
    organization_id: str
    project_id: str
    title: str
    context: str
    problem: str
    alternatives: list[str]
    chosen_solution: str
    rationale: str
    consequences: str
    status: str
    author_user_id: str
    supporting_source_ids: list[str]
    created_at: datetime


class QuestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=500)
    description: str = Field(default="", max_length=5000)
    priority: Literal["low", "medium", "high"] = "medium"
    assigned_user_id: str | None = None
    supporting_source_ids: list[str] = Field(default_factory=list)


class QuestionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "in_progress", "resolved", "closed"] | None = None
    resolution_summary: str | None = Field(default=None, max_length=5000)
    assigned_user_id: str | None = None


class QuestionOut(BaseModel):
    id: str
    organization_id: str
    project_id: str
    question: str
    description: str
    status: str
    priority: str
    assigned_user_id: str | None
    resolution_summary: str | None
    supporting_source_ids: list[str]
    created_at: datetime


class KnowledgeExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(..., min_length=1, max_length=36)


class KnowledgeCorrectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=1, max_length=2000)
    suggested_correction: str = Field(..., min_length=1, max_length=4000)


class KnowledgeCorrectionResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "reject", "mark_unresolved"]
    resolution_notes: str = Field(default="", max_length=2000)


class KnowledgeFactReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["confirm_human_reviewed", "mark_contradicted", "mark_unresolved", "supersede"]
    notes: str = Field(default="", max_length=2000)
    related_fact_id: str | None = Field(default=None, max_length=36)
    replacement_claim_text: str | None = Field(default=None, max_length=4000)


class DerivedInterpretationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(..., min_length=1, max_length=4000)
    claim_type: ClaimType = ClaimType.RISK
    supporting_fact_ids: list[str] = Field(..., min_length=1, max_length=50)
    supporting_source_ids: list[str] = Field(..., min_length=1, max_length=50)
    derivation_description: str = Field(..., min_length=1, max_length=4000)


class AssistantAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=4000)
    conversation_id: str | None = None
    mode: Literal["general", "project_intelligence"] | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class AssistantConversationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=1, max_length=300)

    @field_validator("title")
    @classmethod
    def _non_blank_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("title cannot be blank.")
        return cleaned


class AssistantEditMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class AssistantRegenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str | None = Field(default=None, max_length=128)


class CodeComponentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=200)
    component_type: Literal[
        "repository",
        "directory",
        "file",
        "module",
        "api_endpoint",
        "api_route",
        "db_model",
        "model",
        "db_migration",
        "worker",
        "frontend_component",
        "test_suite",
        "technical_decision",
        "task",
        "service",
        "ui",
        "external",
    ]
    repo_path: str = Field(default="", max_length=400)
    description: str = Field(default="", max_length=5000)
    owner_user_id: str | None = None


class CodeComponentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    component_type: (
        Literal[
            "repository",
            "directory",
            "file",
            "module",
            "api_endpoint",
            "api_route",
            "db_model",
            "model",
            "db_migration",
            "worker",
            "frontend_component",
            "test_suite",
            "technical_decision",
            "task",
            "service",
            "ui",
            "external",
        ]
        | None
    ) = None
    repo_path: str | None = Field(default=None, max_length=400)
    description: str | None = Field(default=None, max_length=5000)
    owner_user_id: str | None = None


class CodeRelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_component_id: str = Field(..., min_length=1, max_length=36)
    target_component_id: str = Field(..., min_length=1, max_length=36)
    relationship_type: Literal[
        "contains",
        "imports",
        "modified_by",
        "tested_by",
        "implements",
        "depends_on",
        "related_to",
        "documented_by",
        "decided_by",
        "calls",
        "reads",
        "writes",
        "publishes",
    ]
    evidence_source_id: str | None = None


class HandoverCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    departing_user_id: str = Field(..., min_length=1, max_length=36)
    title: str = Field(..., min_length=1, max_length=300)
    handover_reason: Literal["leaving_project", "role_change", "ownership_transfer"] = "leaving_project"
    expected_transition_date: datetime | None = None
    incoming_user_id: str | None = Field(default=None, max_length=36)
    reviewer_user_id: str | None = Field(default=None, max_length=36)
    relevant_responsibilities: list[str] = Field(default_factory=list, max_length=50)
    initiator_notes: str = Field(default="", max_length=5000)
    defer_generation: bool = False


class HandoverDispositionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(..., min_length=1, max_length=36)
    disposition: TaskDisposition
    rationale: str = Field(default="", max_length=2000)
    proposed_owner_user_id: str | None = Field(default=None, max_length=36)
    required_next_action: str = Field(default="", max_length=2000)


class HandoverVersionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_summary: str = Field(..., min_length=1, max_length=2000)
    notes: str = Field(default="", max_length=10_000)
    dispositions: list[HandoverDispositionInput] = Field(default_factory=list)
    flagged_claims: list[str] = Field(default_factory=list, max_length=50)
    clarifications: list[str] = Field(default_factory=list, max_length=50)


class HandoverReviewActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_notes: str = Field(default="", max_length=4000)

    @field_validator("review_notes")
    @classmethod
    def _clean_review_notes(cls, value: str) -> str:
        return value.strip()


class HandoverTaskTransferItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(..., min_length=1, max_length=36)
    new_owner_user_id: str = Field(..., min_length=1, max_length=36)


class HandoverTransferOwnershipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handover_version_id: str = Field(..., min_length=1, max_length=36)
    transfers: list[HandoverTaskTransferItem] = Field(..., min_length=1, max_length=200)
    confirm_reassignment: bool = True


class HandoverApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handover_version_id: str = Field(..., min_length=1, max_length=36)
    approval_type: Literal[
        "departing_member",
        "project_owner",
        "approved_without_departing_member",
    ]
    reason: str = Field(default="", max_length=2000)

    @field_validator("reason")
    @classmethod
    def _clean_reason(cls, value: str) -> str:
        return value.strip()


class HandoverGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handover_version_id: str = Field(..., min_length=1, max_length=36)
    grantee_user_id: str = Field(..., min_length=1, max_length=36)
    expires_in_days: int = Field(default=14, ge=1, le=90)
    scope: dict[str, bool] | None = None


class HandoverAcknowledgeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handover_version_id: str = Field(..., min_length=1, max_length=36)
    notes: str = Field(default="", max_length=2000)


class MemberCardDisputeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dispute_notes: str = Field(..., min_length=1, max_length=4000)


class OnboardingPlanUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day_1_focus: list[str] = Field(default_factory=list, max_length=30)
    week_1_focus: list[str] = Field(default_factory=list, max_length=30)
    checkpoints: list[str] = Field(default_factory=list, max_length=30)
    notes: str = Field(default="", max_length=2000)


class HandoverAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=4000)
    conversation_id: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class PublicGitHubConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo_url: str = Field(..., min_length=1, max_length=500)
    branch: str = Field(default="main", min_length=1, max_length=128)


class GitHubSyncTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    defer_to_worker: bool = False
    idempotency_key: str | None = Field(default=None, max_length=128)


class ContributionLinkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contribution_type: Literal["commit", "pull_request", "changed_file"]
    contribution_id: str = Field(..., min_length=1, max_length=36)
    target_type: Literal[
        "task",
        "decision",
        "open_question",
        "knowledge_fact",
        "handover_version",
        "conversation",
        "code_component",
    ]
    target_id: str = Field(..., min_length=1, max_length=36)
    rationale: str = Field(default="", max_length=2000)


class ContributionLinkReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["confirm", "reject", "supersede"]
    notes: str = Field(default="", max_length=2000)


class RiskEvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stale_decision_days: int | None = Field(default=None, ge=1, le=3650)
    stale_document_days: int | None = Field(default=None, ge=1, le=3650)
    stale_fact_days: int | None = Field(default=None, ge=1, le=3650)
    large_change_line_threshold: int | None = Field(default=None, ge=10, le=50000)
    defer_to_worker: bool = False


class RecommendationActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["accept", "dismiss", "complete", "reopen"]


class ProactiveAlertActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["acknowledge", "dismiss", "resolve"]
    resolution_reason: str | None = Field(default=None, max_length=300)
