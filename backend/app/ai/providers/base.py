"""Abstract AI provider interface for INHERIT.

Per INHERIT Master Specification v3.0 (Section 24.3), application code must
depend on a provider abstraction rather than coupling directly to a specific
model vendor API. Concrete providers (such as a dev-only BharatCode adapter)
must only be wired behind explicit environment guardrails after verifying
official endpoints, commercial usage terms, and model capabilities.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class AIProviderError(Exception):
    """Base error raised when an AI provider operation fails safely."""

    def __init__(
        self,
        message: str,
        *,
        error_category: str = "provider_error",
        status_code: int | None = None,
        upstream_error_code: str | None = None,
        request_id: str | None = None,
        user_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.error_category = error_category
        self.status_code = status_code
        self.upstream_error_code = upstream_error_code
        self.request_id = request_id
        self.user_message = user_message


class AIProviderNotConfiguredError(AIProviderError):
    """Raised when an AI provider lacks verified configuration or credentials."""


class AIRequest(BaseModel):
    """Normalized inference request passed to an AIProvider implementation."""

    model_config = ConfigDict(extra="forbid")

    system_prompt: str = Field(..., min_length=1, max_length=100_000)
    user_prompt: str = Field(..., min_length=1, max_length=200_000)
    model: str | None = Field(default=None, max_length=128)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0, le=128_000)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    prompt_version: str = Field(default="v1", min_length=1, max_length=64)
    operation_type: str | None = Field(default=None, max_length=64)
    json_mode: bool = False

    @field_validator("system_prompt", "user_prompt", "prompt_version")
    @classmethod
    def _require_non_blank(cls, value: str, info) -> str:
        if not value.strip():
            raise ValueError(f"{info.field_name} must not be blank.")
        return value


class AIResponse(BaseModel):
    """Normalized inference response returned by an AIProvider implementation."""

    model_config = ConfigDict(extra="forbid")

    content: str = Field(..., max_length=500_000)
    provider: str = Field(..., min_length=1, max_length=64)
    model: str = Field(..., min_length=1, max_length=128)
    prompt_version: str = Field(..., min_length=1, max_length=64)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    latency_ms: float | None = Field(default=None, ge=0.0)
    finish_reason: str | None = Field(default=None, max_length=64)
    request_id: str | None = Field(default=None, max_length=128)

    @field_validator("provider", "model", "prompt_version")
    @classmethod
    def _require_non_blank(cls, value: str, info) -> str:
        if not value.strip():
            raise ValueError(f"{info.field_name} must not be blank.")
        return value


class AIProvider(ABC):
    """Abstract base class for text and structured-output AI inference."""

    @abstractmethod
    async def generate(self, request: AIRequest) -> AIResponse:
        """Generate an unstructured text response for the given request."""

    @abstractmethod
    async def generate_structured(
        self,
        request: AIRequest,
        schema: type[SchemaT],
    ) -> SchemaT:
        """Generate and validate a structured response against a Pydantic schema."""

    @abstractmethod
    def generate_stream(self, request: AIRequest) -> AsyncIterator[str]:
        """Return an AsyncIterator yielding partial text chunks for the request."""


class EmbeddingProvider(ABC):
    """Separate interface for embedding generation (Spec Section 24.4)."""

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Generate embedding vectors for document chunks."""

    @abstractmethod
    async def embed_query(self, query: str) -> list[float]:
        """Generate an embedding vector for a search query."""
