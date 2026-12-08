"""Backend RBAC, tenant isolation, and privacy boundary enforcement."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.errors import ForbiddenError, NotFoundError
from backend.app.db.session import set_tenant_context
from backend.app.models.handover import HandoverAccessGrant
from backend.app.models.tenancy import OrganizationMember, Project, ProjectMember, User

ORG_ROLES = {"org_owner", "org_admin", "org_member"}
ORG_ADMIN_ROLES = {"org_owner", "org_admin"}

PROJECT_ROLES = {
    "project_owner",
    "project_admin",
    "member",
    "viewer",
    "incoming_member",
}
PROJECT_STANDARD_ROLES = {"project_owner", "project_admin", "member", "viewer"}
PROJECT_WRITE_ROLES = {"project_owner", "project_admin", "member"}
PROJECT_ADMIN_ROLES = {"project_owner", "project_admin"}


def require_org_member(
    db: Session,
    organization_id: str,
    user: User,
    allowed_roles: set[str] | None = None,
) -> OrganizationMember:
    """Bind tenant context and verify user belongs to the organization."""
    set_tenant_context(db, organization_id)
    membership = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == user.id,
        )
    )
    if membership is None:
        raise NotFoundError("Organization not found or access denied.")
    if allowed_roles is not None and membership.role not in allowed_roles:
        raise ForbiddenError("Organization role lacks permission for this action.")
    return membership


def require_project_in_org(
    db: Session,
    organization_id: str,
    project_id: str,
) -> Project:
    """Verify that the project exists and belongs to the specified organization."""
    set_tenant_context(db, organization_id)
    project = db.scalar(
        select(Project).where(
            Project.organization_id == organization_id,
            Project.id == project_id,
        )
    )
    if project is None:
        raise NotFoundError("Project not found in organization.")
    return project


def require_project_member(
    db: Session,
    organization_id: str,
    project_id: str,
    user: User,
    allowed_roles: set[str] | None = None,
) -> ProjectMember:
    """Verify explicit project membership (org ownership alone does NOT grant access)."""
    require_org_member(db, organization_id, user)
    require_project_in_org(db, organization_id, project_id)

    membership = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user.id,
        )
    )
    if membership is None:
        raise ForbiddenError(
            "Explicit project membership is required to access project content."
        )
    if allowed_roles is not None and membership.role not in allowed_roles:
        raise ForbiddenError("Project role lacks permission for this action.")
    return membership


def has_active_handover_grant(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    user_id: str,
) -> HandoverAccessGrant | None:
    """Return an active, unexpired, unrevoked HandoverAccessGrant if one exists."""
    now = datetime.now(timezone.utc)
    grants = db.scalars(
        select(HandoverAccessGrant).where(
            HandoverAccessGrant.organization_id == organization_id,
            HandoverAccessGrant.project_id == project_id,
            HandoverAccessGrant.handover_id == handover_id,
            HandoverAccessGrant.handover_version_id == handover_version_id,
            HandoverAccessGrant.grantee_user_id == user_id,
            HandoverAccessGrant.revoked_at.is_(None),
        )
    ).all()
    for grant in grants:
        if grant.expires_at is None:
            return grant
        exp = grant.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp > now:
            return grant
    return None
