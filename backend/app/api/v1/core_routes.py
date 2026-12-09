"""Health, authentication, organizations, projects, notifications, and audit-log endpoints."""

from __future__ import annotations

import hmac
import json

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from backend.app.api.deps import (
    TransactionalAPIRoute,
    activate_tenant_context,
    get_app_settings,
    get_current_user,
    get_db,
)
from backend.app.core.config import Settings
from backend.app.core.errors import ConflictError, ForbiddenError, NotFoundError
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import utc_now
from backend.app.models.operations import AuditLog, Notification
from backend.app.models.tenancy import (
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
    User,
)
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.schemas.api import (
    DevLoginRequest,
    DevLoginResponse,
    OrganizationCreate,
    OrganizationMemberAdd,
    OrganizationMemberOut,
    OrganizationOut,
    ProjectCreate,
    ProjectMemberAdd,
    ProjectMemberOut,
    ProjectOut,
    ProjectUpdate,
    UserOut,
)
from backend.app.security.auth import AuthError, DevJwtAuthProvider, build_auth_provider
from backend.app.security.rbac import (
    ORG_ADMIN_ROLES,
    PROJECT_ADMIN_ROLES,
    require_org_member,
    require_project_member,
)
from backend.app.services.audit import create_notification, record_audit_log

router = APIRouter(route_class=TransactionalAPIRoute)


@router.get("/health")
def health_check() -> dict[str, str]:
    """Liveness probe endpoint (does not depend on external AI/DB services)."""
    return {"status": "ok", "service": "inherit-api"}


@router.get("/ready")
def readiness_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
):
    """Readiness probe reporting DB, worker, and AI provider status safely."""
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
        metrics_registry.increment("db_readiness_failures_total")

    if settings.ai_provider_mode == "mock" and (
        settings.inherit_env in {"development", "test"}
        or (settings.inherit_env == "staging" and settings.allow_staging_mock_ai)
    ):
        ai_status = "mock_ready"
    elif (
        settings.inherit_env in {"development", "test"}
        and settings.allow_dev_ai_provider
        and bool(settings.bharatcode_api_key and settings.bharatcode_base_url and settings.bharatcode_model)
    ):
        ai_status = "dev_bharatcode_configured"
    else:
        ai_status = "unavailable_or_unconfigured"

    payload = {
        "app_alive": True,
        "database_available": db_ok,
        "worker_mode": "in_repo_tenant_runner",
        "ai_provider": ai_status,
    }
    status_code = 200 if db_ok else 503
    return JSONResponse(status_code=status_code, content=payload)


@router.get("/metrics")
def get_metrics(
    authorization: str | None = Header(default=None),
    x_metrics_token: str | None = Header(default=None, alias="X-Metrics-Token"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, float | int]:
    """Return aggregate operational counters strictly to authorized monitoring/operator callers."""
    configured_token = settings.metrics_auth_token.strip()
    presented_bearer = (
        authorization.split(" ", 1)[1].strip()
        if authorization and authorization.lower().startswith("bearer ")
        else ""
    )

    if configured_token:
        if x_metrics_token and hmac.compare_digest(x_metrics_token.strip(), configured_token):
            return metrics_registry.snapshot()
        if presented_bearer and hmac.compare_digest(presented_bearer, configured_token):
            return metrics_registry.snapshot()

    if not presented_bearer:
        raise AuthError("Monitoring or operator authentication is required for metrics.")

    caller = get_current_user(authorization=authorization, db=db, settings=settings)
    allowed_operators = {
        s.strip() for s in settings.metrics_operator_subjects.split(",") if s.strip()
    }
    if caller.external_subject not in allowed_operators:
        raise ForbiddenError("Dedicated monitoring/operator permission is required for metrics.")
    return metrics_registry.snapshot()


@router.post("/auth/dev-login", response_model=DevLoginResponse)
def dev_login(
    payload: DevLoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DevLoginResponse:
    """Development/test-only token issuance; disabled in staging and production."""
    if settings.inherit_env not in {"development", "test"} or settings.auth_provider_mode != "dev_jwt":
        raise ForbiddenError("Dev login is disabled in this environment.")

    provider = build_auth_provider(settings)
    assert isinstance(provider, DevJwtAuthProvider)

    email = payload.email.strip().lower()
    subject = f"dev:{email}"
    user = db.scalar(select(User).where(User.external_subject == subject))
    if user is None:
        user = User(
            external_subject=subject,
            email=email,
            display_name=payload.display_name.strip(),
        )
        db.add(user)
        db.flush()

    token = provider.issue_dev_token(
        subject=user.external_subject,
        email=user.email,
        display_name=user.display_name,
    )
    return DevLoginResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
    )


@router.get("/auth/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(
        id=current_user.id,
        email=current_user.email,
        display_name=current_user.display_name,
    )


@router.post("/organizations", response_model=OrganizationOut, status_code=201)
def create_organization(
    payload: OrganizationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationOut:
    existing = db.scalar(select(Organization).where(Organization.slug == payload.slug))
    if existing is not None:
        raise ConflictError("Organization slug already exists.")

    org = Organization(
        name=payload.name.strip(),
        slug=payload.slug,
        owner_user_id=current_user.id,
    )
    db.add(org)
    db.flush()

    activate_tenant_context(db, org.id)
    member = OrganizationMember(
        organization_id=org.id,
        user_id=current_user.id,
        role="org_owner",
    )
    db.add(member)
    record_audit_log(
        db,
        org.id,
        current_user.id,
        "organization.created",
        "organization",
        org.id,
    )
    return OrganizationOut(
        id=org.id,
        name=org.name,
        slug=org.slug,
        owner_user_id=org.owner_user_id,
        ai_daily_token_limit=org.ai_daily_token_limit,
        role="org_owner",
    )


@router.get("/organizations", response_model=list[OrganizationOut])
def list_my_organizations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrganizationOut]:
    rows = db.execute(
        select(Organization, OrganizationMember.role)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == current_user.id)
    ).all()
    return [
        OrganizationOut(
            id=org.id,
            name=org.name,
            slug=org.slug,
            owner_user_id=org.owner_user_id,
            ai_daily_token_limit=org.ai_daily_token_limit,
            role=role,
        )
        for org, role in rows
    ]


@router.get("/organizations/{organization_id}/members", response_model=list[OrganizationMemberOut])
def list_organization_members(
    organization_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrganizationMemberOut]:
    require_org_member(db, organization_id, current_user)
    activate_tenant_context(db, organization_id)

    rows = db.execute(
        select(OrganizationMember, User)
        .join(User, User.id == OrganizationMember.user_id)
        .where(OrganizationMember.organization_id == organization_id)
    ).all()
    return [
        OrganizationMemberOut(
            id=m.id,
            organization_id=m.organization_id,
            user_id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=m.role,
        )
        for m, u in rows
    ]


@router.post(
    "/organizations/{organization_id}/members",
    response_model=OrganizationMemberOut,
    status_code=201,
)
def add_organization_member(
    organization_id: str,
    payload: OrganizationMemberAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationMemberOut:
    require_org_member(db, organization_id, current_user, allowed_roles=ORG_ADMIN_ROLES)
    activate_tenant_context(db, organization_id)

    email = payload.email.strip().lower()
    target_user = db.scalar(select(User).where(User.email == email))
    if target_user is None:
        target_user = User(
            external_subject=f"dev:{email}",
            email=email,
            display_name=(payload.display_name or email.split("@")[0]).strip(),
        )
        db.add(target_user)
        db.flush()

    existing = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == target_user.id,
        )
    )
    if existing is not None:
        raise ConflictError("User is already a member of this organization.")

    member = OrganizationMember(
        organization_id=organization_id,
        user_id=target_user.id,
        role=payload.role,
    )
    db.add(member)
    db.flush()
    record_audit_log(
        db,
        organization_id,
        current_user.id,
        "organization.member_added",
        "organization_member",
        member.id,
        metadata={"target_user_id": target_user.id, "role": payload.role},
    )
    return OrganizationMemberOut(
        id=member.id,
        organization_id=organization_id,
        user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=member.role,
    )


@router.post(
    "/organizations/{organization_id}/projects",
    response_model=ProjectOut,
    status_code=201,
)
def create_project(
    organization_id: str,
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    require_org_member(db, organization_id, current_user)
    activate_tenant_context(db, organization_id)

    existing = db.scalar(
        select(Project).where(
            Project.organization_id == organization_id,
            Project.slug == payload.slug,
        )
    )
    if existing is not None:
        raise ConflictError("Project slug already exists in this organization.")

    project = Project(
        organization_id=organization_id,
        name=payload.name.strip(),
        slug=payload.slug,
        description=payload.description,
        goals=payload.goals,
        tech_stack=payload.tech_stack,
        created_by_user_id=current_user.id,
    )
    db.add(project)
    db.flush()

    pm = ProjectMember(
        organization_id=organization_id,
        project_id=project.id,
        user_id=current_user.id,
        role="project_owner",
    )
    db.add(pm)
    record_audit_log(
        db,
        organization_id,
        current_user.id,
        "project.created",
        "project",
        project.id,
        project_id=project.id,
    )
    return ProjectOut(
        id=project.id,
        organization_id=project.organization_id,
        name=project.name,
        slug=project.slug,
        description=project.description,
        goals=project.goals,
        tech_stack=project.tech_stack,
        status=project.status,
        repository_url=project.repository_url,
        role="project_owner",
    )


@router.get("/organizations/{organization_id}/projects", response_model=list[ProjectOut])
def list_my_projects(
    organization_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectOut]:
    require_org_member(db, organization_id, current_user)
    activate_tenant_context(db, organization_id)

    # Organization membership alone does NOT reveal projects the user is not a member of.
    rows = db.execute(
        select(Project, ProjectMember.role)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(
            Project.organization_id == organization_id,
            ProjectMember.user_id == current_user.id,
        )
    ).all()
    return [
        ProjectOut(
            id=p.id,
            organization_id=p.organization_id,
            name=p.name,
            slug=p.slug,
            description=p.description,
            goals=p.goals,
            tech_stack=p.tech_stack,
            status=p.status,
            repository_url=p.repository_url,
            role=role,
        )
        for p, role in rows
    ]


@router.patch(
    "/organizations/{organization_id}/projects/{project_id}",
    response_model=ProjectOut,
)
def update_project(
    organization_id: str,
    project_id: str,
    payload: ProjectUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    membership = require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_ADMIN_ROLES,
    )
    activate_tenant_context(db, organization_id)

    project = get_scoped_or_404(db, Project, project_id, organization_id, detail="Project not found.")
    changed_fields: list[str] = []
    for field_name in ("name", "description", "goals", "tech_stack", "status"):
        val = getattr(payload, field_name)
        if val is not None:
            cleaned = val.strip() if field_name == "name" else val
            if getattr(project, field_name) != cleaned:
                setattr(project, field_name, cleaned)
                changed_fields.append(field_name)

    if changed_fields:
        record_audit_log(
            db,
            organization_id,
            current_user.id,
            "project.updated",
            "project",
            project.id,
            project_id=project.id,
            metadata={"changed_fields": changed_fields},
        )
    return ProjectOut(
        id=project.id,
        organization_id=project.organization_id,
        name=project.name,
        slug=project.slug,
        description=project.description,
        goals=project.goals,
        tech_stack=project.tech_stack,
        status=project.status,
        repository_url=project.repository_url,
        role=membership.role,
    )


@router.get(
    "/organizations/{organization_id}/projects/{project_id}/members",
    response_model=list[ProjectMemberOut],
)
def list_project_members(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProjectMemberOut]:
    require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)

    rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
        )
    ).all()
    return [
        ProjectMemberOut(
            id=pm.id,
            organization_id=pm.organization_id,
            project_id=pm.project_id,
            user_id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=pm.role,
        )
        for pm, u in rows
    ]


@router.post(
    "/organizations/{organization_id}/projects/{project_id}/members",
    response_model=ProjectMemberOut,
    status_code=201,
)
def add_project_member(
    organization_id: str,
    project_id: str,
    payload: ProjectMemberAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectMemberOut:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)

    org_member = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id == payload.user_id,
        )
    )
    if org_member is None:
        raise NotFoundError("Target user must belong to the same organization.")

    target_user = db.scalar(select(User).where(User.id == payload.user_id))
    assert target_user is not None

    existing = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == payload.user_id,
        )
    )
    if existing is not None:
        raise ConflictError("User is already a member of this project.")

    pm = ProjectMember(
        organization_id=organization_id,
        project_id=project_id,
        user_id=target_user.id,
        role=payload.role,
    )
    db.add(pm)
    db.flush()
    create_notification(
        db,
        organization_id,
        target_user.id,
        "project_membership_changed",
        "project",
        project_id,
        f"You were added to project with role '{payload.role}'.",
        project_id=project_id,
    )
    record_audit_log(
        db,
        organization_id,
        current_user.id,
        "project.member_added",
        "project_member",
        pm.id,
        project_id=project_id,
        metadata={"target_user_id": target_user.id, "role": payload.role},
    )
    return ProjectMemberOut(
        id=pm.id,
        organization_id=organization_id,
        project_id=project_id,
        user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=pm.role,
    )


@router.get("/organizations/{organization_id}/audit-logs")
def list_audit_logs(
    organization_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_org_member(db, organization_id, current_user, allowed_roles=ORG_ADMIN_ROLES)
    activate_tenant_context(db, organization_id)

    total = db.scalar(
        select(func.count(AuditLog.id)).where(AuditLog.organization_id == organization_id)
    )
    logs = db.scalars(
        select(AuditLog)
        .where(AuditLog.organization_id == organization_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [
            {
                "id": log.id,
                "organization_id": log.organization_id,
                "project_id": log.project_id,
                "actor_user_id": log.actor_user_id,
                "action": log.action,
                "resource_type": log.resource_type,
                "resource_id": log.resource_id,
                "metadata": json.loads(log.metadata_json or "{}"),
                "created_at": log.created_at,
            }
            for log in logs
        ],
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
    }


@router.get("/notifications")
def list_my_notifications(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    items = db.scalars(
        select(Notification)
        .where(Notification.recipient_user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "id": n.id,
            "organization_id": n.organization_id,
            "project_id": n.project_id,
            "event_type": n.event_type,
            "resource_type": n.resource_type,
            "resource_id": n.resource_id,
            "message": n.message,
            "is_read": n.is_read,
            "created_at": n.created_at,
        }
        for n in items
    ]


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    notif = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_user_id == current_user.id,
        )
    )
    if notif is None:
        raise NotFoundError("Notification not found.")
    notif.is_read = True
    notif.read_at = utc_now()
    return {"ok": True}
