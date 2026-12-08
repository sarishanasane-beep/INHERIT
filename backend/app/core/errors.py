"""Standardized domain exceptions and HTTP error envelope helpers."""

from __future__ import annotations

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse

from backend.app.core.logging import request_id_ctx


class AppError(Exception):
    """Base application error translated into sanitized JSON responses."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class NotFoundError(AppError):
    """Resource not found (or hidden to avoid cross-tenant existence leakage)."""

    def __init__(self, message: str = "Resource not found.") -> None:
        super().__init__("not_found", message, status.HTTP_404_NOT_FOUND)


class ForbiddenError(AppError):
    """Caller lacks required organization, project, or resource permission."""

    def __init__(self, message: str = "Insufficient permissions.") -> None:
        super().__init__("forbidden", message, status.HTTP_403_FORBIDDEN)


class ConflictError(AppError):
    """Operation conflicts with existing state (e.g., immutable approved handover)."""

    def __init__(self, message: str = "Resource state conflict.") -> None:
        super().__init__("conflict", message, status.HTTP_409_CONFLICT)


class ValidationDomainError(AppError):
    """Domain-level input or state-transition validation error."""

    def __init__(self, message: str) -> None:
        super().__init__("validation_error", message, status.HTTP_422_UNPROCESSABLE_CONTENT)


def build_error_payload(code: str, message: str) -> dict[str, dict[str, str | None]]:
    """Build consistent sanitized error payload."""
    return {
        "error": {
            "code": code,
            "message": message,
            "request_id": request_id_ctx.get(),
        }
    }


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=build_error_payload(exc.code, exc.message),
    )


async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=build_error_payload("http_error", str(exc.detail)),
    )


async def unhandled_exception_handler(_: Request, __: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=build_error_payload(
            "internal_error",
            "An unexpected internal error occurred.",
        ),
    )
