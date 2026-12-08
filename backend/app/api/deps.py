"""FastAPI dependencies for database sessions, authentication, and tenant context."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import org_id_ctx
from backend.app.db.session import clear_tenant_context, set_tenant_context
from backend.app.models.tenancy import User
from backend.app.security.auth import AuthError, build_auth_provider


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy session."""
    session_factory = request.app.state.session_factory
    db: Session = session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        clear_tenant_context(db)
        org_id_ctx.set(None)
        db.close()


def get_app_settings(request: Request) -> Settings:
    """Return the Settings bound to this FastAPI app instance."""
    return getattr(request.app.state, "settings", get_settings())


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Authenticate caller via configured AuthProvider and resolve User record."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Missing bearer authorization header.")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise AuthError("Empty bearer token.")

    provider = build_auth_provider(settings)
    auth_user = provider.verify_token(token)

    user = db.scalar(select(User).where(User.external_subject == auth_user.subject))
    if user is None:
        user = User(
            external_subject=auth_user.subject,
            email=auth_user.email,
            display_name=auth_user.display_name,
        )
        db.add(user)
        db.flush()
    if not user.is_active:
        raise AuthError("User account is inactive.")
    return user


def activate_tenant_context(db: Session, organization_id: str) -> None:
    """Bind transaction-local tenant context for RLS and structured logging."""
    org_id_ctx.set(organization_id)
    set_tenant_context(db, organization_id)
