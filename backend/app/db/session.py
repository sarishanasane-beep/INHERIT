"""Database engine, session factory, and transaction-local tenant context helpers."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import get_settings


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine with dialect-appropriate safety settings."""
    url = database_url or get_settings().database_url
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fks(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a SQLAlchemy session factory."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def set_tenant_context(db: Session, organization_id: str) -> None:
    """Set transaction-local tenant context for PostgreSQL RLS and session tracking.

    Uses PostgreSQL ``set_config(..., is_local=true)`` inside the active
    transaction so tenant state never leaks across pooled connections.
    """
    if not organization_id or not organization_id.strip():
        raise ValueError("organization_id must be a non-empty string.")
    db.info["organization_id"] = organization_id
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        db.execute(
            text("SELECT set_config('app.current_organization_id', :org_id, true)"),
            {"org_id": organization_id},
        )


def set_user_context(db: Session, user_id: str) -> None:
    """Set transaction-local user identity context for self-scoped RLS policies."""
    if not user_id or not user_id.strip():
        raise ValueError("user_id must be a non-empty string.")
    db.info["user_id"] = user_id
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        db.execute(
            text("SELECT set_config('app.current_user_id', :user_id, true)"),
            {"user_id": user_id},
        )


def clear_tenant_context(db: Session) -> None:
    """Clear local tenant and user metadata on the session."""
    db.info.pop("organization_id", None)
    db.info.pop("user_id", None)
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql" and db.in_transaction():
        db.execute(text("SELECT set_config('app.current_organization_id', '', true)"))
        db.execute(text("SELECT set_config('app.current_user_id', '', true)"))


@contextmanager
def tenant_transaction(
    session_factory: sessionmaker[Session],
    organization_id: str,
) -> Generator[Session, None, None]:
    """Open an isolated transaction with explicit transaction-local tenant context."""
    db = session_factory()
    try:
        set_tenant_context(db, organization_id)
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        clear_tenant_context(db)
        db.close()
