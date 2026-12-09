"""FastAPI dependencies for database sessions, authentication, and tenant context."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, Header, Request
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import org_id_ctx
from backend.app.db.session import clear_tenant_context, set_tenant_context, set_user_context
from backend.app.models.tenancy import User
from backend.app.security.auth import AuthError, AuthUser, build_auth_provider, build_external_subject


class TransactionalAPIRoute(APIRoute):
    """Commit active DB transactions BEFORE HTTP response bytes are flushed to clients."""

    def get_route_handler(self):
        original_route_handler = super().get_route_handler()

        async def custom_route_handler(request: Request):
            response = await original_route_handler(request)
            db: Session | None = getattr(request.state, "_inherit_db", None)
            if db is not None and (db.in_transaction() or bool(db.new or db.dirty or db.deleted)):
                # Commit while transaction-local RLS context (app.current_organization_id /
                # app.current_user_id) is still active so newly added/dirty ORM rows pass WITH CHECK.
                db.commit()
                clear_tenant_context(db)
            elif db is not None:
                clear_tenant_context(db)
            return response

        return custom_route_handler


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy session."""
    session_factory = request.app.state.session_factory
    db: Session = session_factory()
    request.state._inherit_db = db
    try:
        yield db
        if db.in_transaction():
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        clear_tenant_context(db)
        org_id_ctx.set(None)
        request.state._inherit_db = None
        db.close()


def get_app_settings(request: Request) -> Settings:
    """Return the Settings bound to this FastAPI app instance."""
    return getattr(request.app.state, "settings", get_settings())


def resolve_or_provision_user(db: Session, auth_user: AuthUser) -> User:
    """Resolve user strictly by canonical (issuer, subject), handling IdP email updates safely."""
    external_subject = build_external_subject(auth_user)
    normalized_email = auth_user.email.strip().lower()
    display_name = auth_user.display_name.strip() or normalized_email

    user = db.scalar(select(User).where(User.external_subject == external_subject))
    if user is None:
        email_conflict = db.scalar(select(User).where(User.email == normalized_email))
        if email_conflict is not None:
            raise AuthError("Account email is already bound to a different identity.")
        user = User(
            external_subject=external_subject,
            email=normalized_email,
            display_name=display_name,
        )
        db.add(user)
        db.flush()
    else:
        if not user.is_active:
            raise AuthError("User account is inactive.")
        if normalized_email and user.email != normalized_email:
            email_conflict = db.scalar(
                select(User).where(User.email == normalized_email, User.id != user.id)
            )
            if email_conflict is not None:
                raise AuthError("Authenticated email conflicts with another account.")
            user.email = normalized_email
        if display_name and user.display_name != display_name:
            user.display_name = display_name
        db.flush()

    if not user.is_active:
        raise AuthError("User account is inactive.")
    return user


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
    user = resolve_or_provision_user(db, auth_user)
    set_user_context(db, user.id)
    return user


def activate_tenant_context(db: Session, organization_id: str) -> None:
    """Bind transaction-local tenant context for RLS and structured logging."""
    org_id_ctx.set(organization_id)
    set_tenant_context(db, organization_id)
