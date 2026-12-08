"""Pydantic v2 schemas for INHERIT Phase 0 knowledge extraction and handover validation.

Key domain invariants enforced here (Spec v3.0 Sections 11, 12, 19.4):
1. Origin and validation_status are separate dimensions and must not be collapsed.
2. AI-generated interpretations must never be represented as verified direct facts.
3. Claims cannot be marked verified_against_source without non-empty sources and a
   meaningful evidence span.
4. Duplicate source/fact/task identifiers are rejected.
5. Task status and handover disposition are independent; handover disposition
   must never include "completed".
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

MIN_EVIDENCE_SPAN_CHARS = 12
MIN_EVIDENCE_WORD_CHARS = 3
_WORD_CHAR_RE = re.compile(r"[A-Za-z0-9]")


class SourceType(str, Enum):
    """Permitted project source categories for Phase 0 knowledge extraction."""

    OVERVIEW = "overview"
    ARCHITECTURE_DOC = "architecture_doc"
    TASK = "task"
    DECISION = "decision"
    PARAMETER_CHANGE = "parameter_change"
    DISCUSSION = "discussion"
    RESPONSIBILITY = "responsibility"
    OPEN_QUESTION = "open_question"
    CODE_NOTE = "code_note"


class ClaimType(str, Enum):
    """Structured types of project knowledge claims."""

    PROJECT_FACT = "project_fact"
    TECHNICAL_DECISION = "technical_decision"
    TASK_STATUS = "task_status"
    IMPLEMENTATION_DETAIL = "implementation_detail"
    PARAMETER_CHANGE = "parameter_change"
    DEPENDENCY = "dependency"
    RISK = "risk"
    OPEN_QUESTION = "open_question"
    RESPONSIBILITY = "responsibility"
    CONTRADICTION = "contradiction"


class ClaimOrigin(str, Enum):
    """Where a claim came from (independent from validation status)."""

    OBSERVED_IN_RECORD = "observed_in_record"
    STATED_BY_MEMBER = "stated_by_member"
    AI_GENERATED_INTERPRETATION = "ai_generated_interpretation"
    IMPORTED_EXTERNAL = "imported_external"


class ValidationStatus(str, Enum):
    """Deterministic validation state of a claim (independent from origin)."""

    VERIFIED_AGAINST_SOURCE = "verified_against_source"
    UNRESOLVED = "unresolved"
    CONTRADICTED = "contradicted"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class TaskStatus(str, Enum):
    """Current operational status of a task (Spec Section 8.2)."""

    BACKLOG = "backlog"
    TO_DO = "to_do"
    IN_PROGRESS = "in_progress"
    IN_REVIEW = "in_review"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TaskDisposition(str, Enum):
    """Handover disposition for a task (Spec Section 19.4).

    Intentionally excludes 'completed' because completion belongs to TaskStatus.
    """

    CONTINUE_AS_IS = "continue_as_is"
    NEEDS_REWORK = "needs_rework"
    BLOCKED = "blocked"
    DROP = "drop"


def is_meaningful_evidence_span(text: str) -> bool:
    """Return True if supporting text meets minimum length and word-character bounds."""
    stripped = text.strip()
    if len(stripped) < MIN_EVIDENCE_SPAN_CHARS:
        return False
    return len(_WORD_CHAR_RE.findall(stripped)) >= MIN_EVIDENCE_WORD_CHARS


def _require_non_blank(value: str, field_name: str) -> str:
    """Ensure a string field is not empty or whitespace-only."""
    if not value or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value


def _validate_unique_non_blank_ids(
    values: list[str],
    field_name: str,
    max_length: int = 128,
) -> list[str]:
    """Validate that a list of identifiers contains only unique, non-blank strings."""
    seen: set[str] = set()
    for item in values:
        _require_non_blank(item, f"{field_name}[]")
        if len(item) > max_length:
            raise ValueError(f"{field_name}[] exceeds max length of {max_length}.")
        if item in seen:
            raise ValueError(f"{field_name} contains duplicate identifier '{item}'.")
        seen.add(item)
    return values


def _validate_non_blank_string_list(
    values: list[str],
    field_name: str,
    max_length: int = 4000,
) -> list[str]:
    """Validate that every string in a list is non-blank and within length bounds."""
    for item in values:
        _require_non_blank(item, f"{field_name}[]")
        if len(item) > max_length:
            raise ValueError(f"{field_name}[] exceeds max length of {max_length}.")
    return values


class SourceRecord(BaseModel):
    """Immutable snapshot of a project source used as evidence."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., max_length=128)
    project_id: str = Field(..., max_length=128)
    source_type: SourceType
    content: str = Field(..., max_length=200_000)
    version: str = Field(..., max_length=64)
    title: str | None = Field(default=None, max_length=500)

    @field_validator("source_id", "project_id", "content", "version")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("title")
    @classmethod
    def _validate_optional_title(cls, value: str | None) -> str | None:
        if value is not None:
            _require_non_blank(value, "title")
        return value


class ExtractedClaim(BaseModel):
    """A candidate or validated direct claim extracted from project sources."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., max_length=128)
    claim: str = Field(..., max_length=4000)
    claim_type: ClaimType
    origin: ClaimOrigin
    source_ids: list[str] = Field(default_factory=list, max_length=50)
    supporting_text: str = Field(default="", max_length=20_000)
    validation_status: ValidationStatus = ValidationStatus.UNRESOLVED

    @field_validator("claim_id", "claim")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("source_ids")
    @classmethod
    def _validate_source_ids(cls, values: list[str]) -> list[str]:
        return _validate_unique_non_blank_ids(values, "source_ids")

    @model_validator(mode="after")
    def _enforce_origin_and_verified_evidence_invariants(self) -> ExtractedClaim:
        if (
            self.origin == ClaimOrigin.AI_GENERATED_INTERPRETATION
            and self.validation_status == ValidationStatus.VERIFIED_AGAINST_SOURCE
        ):
            raise ValueError(
                "An AI-generated interpretation cannot have validation_status "
                "'verified_against_source'."
            )

        if self.validation_status == ValidationStatus.VERIFIED_AGAINST_SOURCE:
            if not self.source_ids:
                raise ValueError(
                    "A claim marked 'verified_against_source' must include at least one source_id."
                )
            if not is_meaningful_evidence_span(self.supporting_text):
                raise ValueError(
                    "A claim marked 'verified_against_source' must include a meaningful "
                    f"supporting_text span (>= {MIN_EVIDENCE_SPAN_CHARS} non-whitespace chars)."
                )
        return self


class DerivedClaim(BaseModel):
    """An AI-generated interpretation derived from underlying facts and sources."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., max_length=128)
    claim: str = Field(..., max_length=4000)
    origin: Literal[ClaimOrigin.AI_GENERATED_INTERPRETATION] = (
        ClaimOrigin.AI_GENERATED_INTERPRETATION
    )
    supporting_fact_ids: list[str] = Field(..., min_length=1, max_length=50)
    supporting_source_ids: list[str] = Field(..., min_length=1, max_length=50)
    derivation_description: str = Field(..., max_length=4000)
    validation_status: ValidationStatus = ValidationStatus.UNRESOLVED

    @field_validator("claim_id", "claim", "derivation_description")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("supporting_fact_ids", "supporting_source_ids")
    @classmethod
    def _validate_non_blank_ids(cls, values: list[str], info) -> list[str]:
        return _validate_unique_non_blank_ids(values, info.field_name)

    @model_validator(mode="after")
    def _forbid_verified_direct_status(self) -> DerivedClaim:
        if self.validation_status == ValidationStatus.VERIFIED_AGAINST_SOURCE:
            raise ValueError(
                "Derived claims are AI interpretations and must never be marked "
                "'verified_against_source'."
            )
        return self


class ResponsibilityItem(BaseModel):
    """A member responsibility entry within a handover draft."""

    model_config = ConfigDict(extra="forbid")

    area: str = Field(..., max_length=256)
    owner: str | None = Field(default=None, max_length=128)
    ownership_confirmed: StrictBool = False
    notes: str = Field(default="", max_length=2000)
    supporting_source_ids: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("area")
    @classmethod
    def _validate_area(cls, value: str) -> str:
        return _require_non_blank(value, "area")

    @field_validator("supporting_source_ids")
    @classmethod
    def _validate_supporting_sources(cls, values: list[str]) -> list[str]:
        return _validate_unique_non_blank_ids(values, "supporting_source_ids")


class HandoverTaskItem(BaseModel):
    """Task snapshot included in a handover draft."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(..., max_length=128)
    title: str = Field(..., max_length=500)
    status: TaskStatus
    assignee: str | None = Field(default=None, max_length=128)
    source_id: str = Field(..., max_length=128)

    @field_validator("task_id", "title", "source_id")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)


class TaskDispositionItem(BaseModel):
    """Handover disposition decision for a specific task."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(..., max_length=128)
    disposition: TaskDisposition
    rationale: str = Field(..., max_length=2000)
    decided_by: str | None = Field(default=None, max_length=128)

    @field_validator("task_id", "rationale")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)


class HandoverDraft(BaseModel):
    """Structured handover draft matching INHERIT v3.0 Section 19.5."""

    model_config = ConfigDict(extra="forbid")

    project_context: str = Field(..., max_length=20_000)
    responsibilities: list[ResponsibilityItem] = Field(default_factory=list, max_length=100)
    current_tasks: list[HandoverTaskItem] = Field(default_factory=list, max_length=200)
    task_dispositions: list[TaskDispositionItem] = Field(default_factory=list, max_length=200)
    technical_context: str = Field(..., max_length=20_000)
    known_problems: list[str] = Field(default_factory=list, max_length=200)
    open_questions: list[str] = Field(default_factory=list, max_length=200)
    next_actions: list[str] = Field(default_factory=list, max_length=200)
    missing_knowledge: list[str] = Field(default_factory=list, max_length=200)
    sources: list[str] = Field(default_factory=list, max_length=500)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=500)

    @field_validator("project_context", "technical_context")
    @classmethod
    def _validate_non_blank_fields(cls, value: str, info) -> str:
        return _require_non_blank(value, info.field_name)

    @field_validator("known_problems", "open_questions", "next_actions", "missing_knowledge")
    @classmethod
    def _validate_string_lists(cls, values: list[str], info) -> list[str]:
        return _validate_non_blank_string_list(values, info.field_name)

    @field_validator("sources", "supporting_claim_ids")
    @classmethod
    def _validate_id_lists(cls, values: list[str], info) -> list[str]:
        return _validate_unique_non_blank_ids(values, info.field_name)

    @model_validator(mode="after")
    def _validate_unique_task_references(self) -> HandoverDraft:
        seen_tasks: set[str] = set()
        for task in self.current_tasks:
            if task.task_id in seen_tasks:
                raise ValueError(
                    f"Duplicate task_id '{task.task_id}' in current_tasks."
                )
            seen_tasks.add(task.task_id)

        seen_dispositions: set[str] = set()
        for disp in self.task_dispositions:
            if disp.task_id in seen_dispositions:
                raise ValueError(
                    f"Duplicate task_disposition for task_id '{disp.task_id}'."
                )
            seen_dispositions.add(disp.task_id)

        return self
