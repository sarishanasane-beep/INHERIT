"""Database engine, session factory, and transaction-local tenant context helpers."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urlparse

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.core.config import Settings, get_settings


def resolve_postgresql_test_url(
    test_database_url: str | None = None,
    require_pg_rls: bool | None = None,
) -> str | None:
    """Resolve and validate the live PostgreSQL test URL without cached bypasses.

    Reads TEST_DATABASE_URL / TEST_POSTGRES_URL and INHERIT_REQUIRE_PG_RLS dynamically
    from the environment unless explicitly injected, so cached Settings cannot mask
    missing or non-PostgreSQL configurations.
    """
    raw_url = (
        test_database_url
        if test_database_url is not None
        else (os.getenv("TEST_DATABASE_URL") or os.getenv("TEST_POSTGRES_URL") or "")
    ).strip()
    required = (
        require_pg_rls
        if require_pg_rls is not None
        else (os.getenv("INHERIT_REQUIRE_PG_RLS") == "1")
    )

    if not raw_url:
        if required:
            raise ValueError(
                "INHERIT_REQUIRE_PG_RLS=1 requires TEST_DATABASE_URL to point to a PostgreSQL 15+ database."
            )
        return None

    parsed = urlparse(raw_url)
    scheme = parsed.scheme.lower()
    if not (scheme == "postgresql" or scheme.startswith("postgresql+")):
        raise ValueError(
            f"Live PostgreSQL RLS verification requires a PostgreSQL URL (got scheme '{scheme or '<none>'}')."
        )
    if not parsed.hostname or not parsed.path.lstrip("/"):
        raise ValueError("Invalid PostgreSQL TEST_DATABASE_URL: hostname and database name are required.")
    return raw_url


def create_db_engine(
    database_url: str | None = None,
    settings: Settings | None = None,
) -> Engine:
    """Create a SQLAlchemy engine with dialect-appropriate safety, pooling, and timeout settings."""
    cfg = settings or get_settings()
    url = database_url or cfg.database_url
    connect_args: dict[str, object] = {}
    engine_kwargs: dict[str, object] = {
        "pool_pre_ping": True,
    }
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    else:
        connect_args["connect_timeout"] = cfg.db_connect_timeout_seconds
        connect_args["options"] = f"-c statement_timeout={cfg.db_statement_timeout_ms}"
        engine_kwargs.update(
            {
                "pool_size": cfg.db_pool_size,
                "max_overflow": cfg.db_max_overflow,
                "pool_timeout": cfg.db_pool_timeout_seconds,
                "pool_recycle": cfg.db_pool_recycle_seconds,
            }
        )

    engine = create_engine(
        url,
        connect_args=connect_args,
        **engine_kwargs,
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

    Always executes ``set_config(..., is_local=true)`` inside active PostgreSQL
    transactions so nested savepoints, connection invalidations, or raw resets
    can never leave stale session metadata out of sync with PostgreSQL RLS.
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
