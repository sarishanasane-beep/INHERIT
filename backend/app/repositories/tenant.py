"""Tenant-scoped SQLAlchemy query helpers preventing cross-organization leakage."""

from __future__ import annotations

from typing import TypeVar

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from backend.app.core.errors import NotFoundError
from backend.app.db.base import Base

ModelT = TypeVar("ModelT", bound=Base)


def scoped_select(
    model: type[ModelT],
    organization_id: str,
    project_id: str | None = None,
) -> Select[tuple[ModelT]]:
    """Build a SELECT query strictly filtered by organization_id (and optional project_id)."""
    stmt = select(model).where(getattr(model, "organization_id") == organization_id)
    if project_id is not None:
        stmt = stmt.where(getattr(model, "project_id") == project_id)
    return stmt


def get_scoped_or_404(
    db: Session,
    model: type[ModelT],
    record_id: str,
    organization_id: str,
    project_id: str | None = None,
    detail: str = "Resource not found.",
) -> ModelT:
    """Fetch a single record inside the caller's tenant/project scope or raise 404."""
    stmt = scoped_select(model, organization_id, project_id).where(
        getattr(model, "id") == record_id
    )
    record = db.scalar(stmt)
    if record is None:
        raise NotFoundError(detail)
    return record
