"""PostgreSQL RLS verification suite (executes when TEST_DATABASE_URL is configured).

Important: Never falls back to SQLite. If TEST_DATABASE_URL is not configured as a
PostgreSQL URL, live RLS tests skip explicitly rather than faking RLS coverage.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import set_tenant_context

TEST_POSTGRES_URL = os.getenv("TEST_DATABASE_URL") or os.getenv("TEST_POSTGRES_URL") or ""
IS_PG_CONFIGURED = TEST_POSTGRES_URL.startswith("postgresql")


def test_offline_postgresql_migration_sql_contains_rls_and_fks() -> None:
    """Verify Alembic generates PostgreSQL DDL with composite FKs and RLS policies."""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-x",
            "url=postgresql+psycopg://postgres:postgres@localhost:5432/inherit_test",
            "upgrade",
            "head",
            "--sql",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    # Note: alembic.ini sqlalchemy.url may be blank; env.py reads -x or settings.
    assert proc.returncode == 0, proc.stderr
    sql = proc.stdout
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "fk_integration_connections_org_project" in sql
    assert "current_setting('app.current_organization_id', true)" in sql


@pytest.mark.skipif(
    not IS_PG_CONFIGURED,
    reason="TEST_DATABASE_URL not set: live PostgreSQL RLS verification requires PostgreSQL 15+.",
)
def test_live_postgresql_rls_non_superuser_isolation() -> None:
    """Verify Alembic migrations, NOBYPASSRLS role enforcement, and pooled isolation on PostgreSQL."""
    # 1. Run Alembic migrations against the dedicated PostgreSQL test DB
    env = dict(os.environ)
    env["DATABASE_URL"] = TEST_POSTGRES_URL
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        check=True,
    )

    admin_engine = create_engine(TEST_POSTGRES_URL, pool_pre_ping=True)
    with admin_engine.begin() as conn:
        # Ensure non-superuser, NOBYPASSRLS application role exists for true RLS verification
        conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'inherit_app_rls_test') THEN
                        CREATE ROLE inherit_app_rls_test LOGIN PASSWORD 'inherit_rls_test_pw' NOSUPERUSER NOBYPASSRLS;
                    END IF;
                END $$;
                """
            )
        )
        conn.execute(text("GRANT USAGE ON SCHEMA public TO inherit_app_rls_test;"))
        conn.execute(
            text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO inherit_app_rls_test;")
        )

        # Verify role flags strictly enforce RLS
        role_row = conn.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'inherit_app_rls_test'")
        ).one()
        assert role_row[0] is False
        assert role_row[1] is False

        # Verify critical tenant tables have ENABLE and FORCE ROW LEVEL SECURITY set
        rls_tables = conn.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relnamespace = 'public'::regnamespace "
                "AND relname IN ('projects', 'tasks', 'documents', 'knowledge_facts', 'handovers')"
            )
        ).all()
        assert len(rls_tables) == 5
        for relname, relrowsecurity, relforcerowsecurity in rls_tables:
            assert relrowsecurity is True, f"RLS not enabled on {relname}"
            assert relforcerowsecurity is True, f"FORCE RLS not enabled on {relname}"

    # Construct non-privileged connection URL
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(TEST_POSTGRES_URL)
    netloc = f"inherit_app_rls_test:inherit_rls_test_pw@{parsed.hostname}"
    if parsed.port:
        netloc += f":{parsed.port}"
    app_url = urlunparse(parsed._replace(netloc=netloc))
    app_engine = create_engine(app_url, pool_size=1, max_overflow=0)
    SessionLocal = sessionmaker(bind=app_engine)

    with admin_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (id, external_subject, email, display_name, is_active, created_at, updated_at) "
                "VALUES ('u-rls-1', 'sub-rls-1', 'rls1@example.com', 'RLS User', true, now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, slug, owner_user_id, ai_daily_token_limit, created_at, updated_at) "
                "VALUES ('org-rls-a', 'RLS Org A', 'rls-org-a', 'u-rls-1', 100000, now(), now()), "
                "('org-rls-b', 'RLS Org B', 'rls-org-b', 'u-rls-1', 100000, now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )

    with SessionLocal() as db:
        # Missing tenant context must see 0 projects
        assert db.execute(text("SELECT count(*) FROM projects")).scalar_one() == 0

        # Org A transaction creates a project
        set_tenant_context(db, "org-rls-a")
        db.execute(
            text(
                "INSERT INTO projects (id, organization_id, name, slug, description, goals, tech_stack, status, created_by_user_id, created_at, updated_at) "
                "VALUES ('proj-rls-a', 'org-rls-a', 'A', 'a', '', '', '', 'active', 'u-rls-1', now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )
        db.commit()

    # Next transaction on the SAME pooled connection without tenant context must NOT leak Org A
    with SessionLocal() as db:
        assert db.execute(text("SELECT count(*) FROM projects")).scalar_one() == 0

        set_tenant_context(db, "org-rls-b")
        assert db.execute(text("SELECT count(*) FROM projects WHERE id = 'proj-rls-a'")).scalar_one() == 0
        db.rollback()
