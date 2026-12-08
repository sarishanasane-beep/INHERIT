"""PostgreSQL RLS verification suite (executes when TEST_DATABASE_URL is configured).

Important: Never falls back to SQLite. If TEST_DATABASE_URL is not configured as a
PostgreSQL URL, live RLS tests skip explicitly rather than faking RLS coverage.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import Settings
from backend.app.db.session import clear_tenant_context, set_tenant_context, set_user_context
from backend.app.main import create_app
from worker.runner import enqueue_tenant_job, process_single_job

TEST_POSTGRES_URL = os.getenv("TEST_DATABASE_URL") or os.getenv("TEST_POSTGRES_URL") or ""
IS_PG_CONFIGURED = TEST_POSTGRES_URL.startswith("postgresql")

TENANT_TABLES = (
    "organization_members",
    "projects",
    "project_members",
    "tasks",
    "task_dependencies",
    "task_history",
    "conversations",
    "conversation_participants",
    "messages",
    "documents",
    "document_versions",
    "source_records",
    "knowledge_facts",
    "correction_requests",
    "technical_decisions",
    "open_questions",
    "code_components",
    "code_relationships",
    "member_knowledge_cards",
    "handovers",
    "handover_versions",
    "handover_items",
    "handover_approvals",
    "handover_access_grants",
    "handover_acknowledgements",
    "notifications",
    "audit_logs",
    "background_jobs",
    "integration_connections",
    "ai_usage_records",
)


def test_offline_postgresql_migration_sql_contains_rls_and_fks() -> None:
    """Verify Alembic generates PostgreSQL DDL with composite FKs and all RLS policies."""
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
    assert proc.returncode == 0, proc.stderr
    sql = proc.stdout
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "fk_integration_connections_org_project" in sql
    assert "current_setting('app.current_organization_id', true)" in sql
    assert "current_setting('app.current_user_id', true)" in sql
    assert "organization_members_self_select" in sql
    assert "notifications_self_select" in sql
    for table in TENANT_TABLES:
        assert f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;' in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;' in sql


def test_live_postgresql_rls_non_superuser_isolation() -> None:
    """Verify migrations, NOBYPASSRLS enforcement across domain tables, pooling, API, and worker."""
    if not IS_PG_CONFIGURED:
        if os.getenv("INHERIT_REQUIRE_PG_RLS") == "1":
            pytest.fail(
                "INHERIT_REQUIRE_PG_RLS=1 requires TEST_DATABASE_URL to point to a PostgreSQL 15+ database."
            )
        pytest.skip("TEST_DATABASE_URL not set: live PostgreSQL RLS verification requires PostgreSQL 15+.")
    # 1. Run Alembic migrations against dedicated PostgreSQL test DB (fresh -> head -> downgrade 0003 -> head)
    env = dict(os.environ)
    env["DATABASE_URL"] = TEST_POSTGRES_URL
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "20261209_0003"], env=env, check=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)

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
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO inherit_app_rls_test;"
            )
        )

        # Verify role flags strictly enforce RLS
        role_row = conn.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'inherit_app_rls_test'")
        ).one()
        assert role_row[0] is False
        assert role_row[1] is False

        # Verify EVERY tenant table has ENABLE and FORCE ROW LEVEL SECURITY set
        rls_tables = conn.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'"
            )
        ).all()
        rls_map = {name: (rls, force) for name, rls, force in rls_tables}
        for table in TENANT_TABLES:
            assert table in rls_map, f"Missing table {table}"
            assert rls_map[table] == (True, True), f"RLS/FORCE RLS mismatch on {table}: {rls_map[table]}"

        # Seed users & synthetic Org A / Org B as admin
        conn.execute(
            text(
                "INSERT INTO users (id, external_subject, email, display_name, is_active, created_at, updated_at) "
                "VALUES ('u-rls-a', 'sub-rls-a', 'rlsa@example.com', 'RLS A', true, now(), now()), "
                "('u-rls-b', 'sub-rls-b', 'rlsb@example.com', 'RLS B', true, now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, slug, owner_user_id, ai_daily_token_limit, created_at, updated_at) "
                "VALUES ('org-rls-a', 'RLS Org A', 'rls-org-a', 'u-rls-a', 100000, now(), now()), "
                "('org-rls-b', 'RLS Org B', 'rls-org-b', 'u-rls-b', 100000, now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )

    parsed = urlparse(TEST_POSTGRES_URL)
    netloc = f"inherit_app_rls_test:inherit_rls_test_pw@{parsed.hostname}"
    if parsed.port:
        netloc += f":{parsed.port}"
    app_url = urlunparse(parsed._replace(netloc=netloc))
    app_engine = create_engine(app_url, pool_size=1, max_overflow=0)
    SessionLocal = sessionmaker(bind=app_engine)

    # Populate domain rows in Org A and Org B using transaction-local tenant contexts
    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-a")
        db.execute(
            text(
                "INSERT INTO organization_members (id, organization_id, user_id, role, created_at, updated_at) "
                "VALUES ('om-a', 'org-rls-a', 'u-rls-a', 'org_owner', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO projects (id, organization_id, name, slug, description, goals, tech_stack, status, created_by_user_id, created_at, updated_at) "
                "VALUES ('proj-rls-a', 'org-rls-a', 'A', 'rls-a', '', '', '', 'active', 'u-rls-a', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO tasks (id, organization_id, project_id, title, description, status, priority, creator_user_id, created_at, updated_at) "
                "VALUES ('task-rls-a', 'org-rls-a', 'proj-rls-a', 'Task A', '', 'to_do', 'medium', 'u-rls-a', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO documents (id, organization_id, project_id, title, description, document_type, uploaded_by_user_id, current_version, mime_type, file_size, checksum, storage_key, processing_status, created_at, updated_at) "
                "VALUES ('doc-rls-a', 'org-rls-a', 'proj-rls-a', 'Doc A', '', 'technical_doc', 'u-rls-a', 1, 'text/plain', 10, 'chk', 'key-a', 'processed', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO knowledge_facts (id, organization_id, project_id, record_kind, claim_type, claim_text, origin, validation_status, review_status, source_ids_json, supporting_fact_ids_json, supporting_text, derivation_description, semantic_support_assessed, created_at, updated_at) "
                "VALUES ('fact-rls-a', 'org-rls-a', 'proj-rls-a', 'extracted', 'architecture', 'Claim A', 'ai_extracted', 'source_verified', 'pending', '[]', '[]', 'Claim A', '', true, now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO technical_decisions (id, organization_id, project_id, title, context, problem, alternatives_json, chosen_solution, rationale, consequences, status, author_user_id, supporting_source_ids_json, created_at, updated_at) "
                "VALUES ('dec-rls-a', 'org-rls-a', 'proj-rls-a', 'ADR A', 'ctx', 'prob', '[]', 'sol', 'rat', '', 'accepted', 'u-rls-a', '[]', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO handovers (id, organization_id, project_id, departing_user_id, created_by_user_id, title, current_version_number, status, created_at, updated_at) "
                "VALUES ('ho-rls-a', 'org-rls-a', 'proj-rls-a', 'u-rls-a', 'u-rls-a', 'HO A', 1, 'draft', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO member_knowledge_cards (id, organization_id, project_id, user_id, responsibilities_json, owned_components_json, open_work_json, supporting_source_ids_json, dispute_notes, created_at, updated_at) "
                "VALUES ('mc-rls-a', 'org-rls-a', 'proj-rls-a', 'u-rls-a', '[]', '[]', '[]', '[]', '', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO notifications (id, organization_id, project_id, recipient_user_id, event_type, resource_type, resource_id, message, is_read, created_at, updated_at) "
                "VALUES ('notif-rls-a', 'org-rls-a', 'proj-rls-a', 'u-rls-a', 'test', 'task', 'task-rls-a', 'Hello A', false, now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.commit()

    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-b")
        db.execute(
            text(
                "INSERT INTO organization_members (id, organization_id, user_id, role, created_at, updated_at) "
                "VALUES ('om-b', 'org-rls-b', 'u-rls-b', 'org_owner', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO projects (id, organization_id, name, slug, description, goals, tech_stack, status, created_by_user_id, created_at, updated_at) "
                "VALUES ('proj-rls-b', 'org-rls-b', 'B', 'rls-b', '', '', '', 'active', 'u-rls-b', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.commit()

    # Matrix check 1: Missing tenant context fails closed across all core tables
    with SessionLocal() as db:
        for tbl in (
            "projects",
            "tasks",
            "documents",
            "knowledge_facts",
            "technical_decisions",
            "handovers",
            "member_knowledge_cards",
            "organization_members",
            "notifications",
        ):
            assert db.execute(text(f"SELECT count(*) FROM {tbl}")).scalar_one() == 0

    # Matrix check 2: Pooled connection switching from Org B never reads Org A rows
    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-b")
        for tbl in (
            "projects",
            "tasks",
            "documents",
            "knowledge_facts",
            "technical_decisions",
            "handovers",
            "member_knowledge_cards",
        ):
            assert (
                db.execute(
                    text(f"SELECT count(*) FROM {tbl} WHERE organization_id = 'org-rls-a'")
                ).scalar_one()
                == 0
            )
        # Matrix check 3: Cross-tenant write rejected by RLS WITH CHECK
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "INSERT INTO tasks (id, organization_id, project_id, title, description, status, priority, creator_user_id, created_at, updated_at) "
                    "VALUES ('bad-write', 'org-rls-a', 'proj-rls-a', 'Bad', '', 'to_do', 'medium', 'u-rls-b', now(), now())"
                )
            )
        db.rollback()

    # Matrix check 4: Cross-tenant composite FK rejected even when tenant context is set
    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-a")
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO tasks (id, organization_id, project_id, title, description, status, priority, creator_user_id, created_at, updated_at) "
                    "VALUES ('bad-fk', 'org-rls-a', 'proj-rls-b', 'Cross FK', '', 'to_do', 'medium', 'u-rls-a', now(), now())"
                )
            )
        db.rollback()

    # Matrix check 5: User self-discovery sees own org membership/notifications only, never other user's
    with SessionLocal() as db:
        set_user_context(db, "u-rls-a")
        assert db.execute(text("SELECT count(*) FROM organization_members")).scalar_one() == 1
        assert db.execute(text("SELECT count(*) FROM notifications")).scalar_one() == 1
        clear_tenant_context(db)
        set_user_context(db, "u-rls-b")
        assert db.execute(text("SELECT count(*) FROM organization_members WHERE user_id = 'u-rls-a'")).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM notifications WHERE recipient_user_id = 'u-rls-a'")).scalar_one() == 0
        db.rollback()

    # Matrix check 6: Full FastAPI + Worker end-to-end execution under NOBYPASSRLS role
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Settings(
            inherit_env="test",
            database_url=app_url,
            local_storage_root=str(Path(tmp) / "storage"),
            auth_provider_mode="dev_jwt",
            auth_jwt_secret="pg-rls-ci-secret-key-at-least-32-bytes",
            ai_provider_mode="mock",
        )
        pg_app = create_app(cfg, init_sqlite_schema=False)
        pg_client = TestClient(pg_app)
        login_resp = pg_client.post(
            "/api/v1/auth/dev-login",
            json={"email": "pguser@example.com", "display_name": "PG User"},
        )
        assert login_resp.status_code == 200
        tok = login_resp.json()["access_token"]
        hdrs = {"Authorization": f"Bearer {tok}"}

        org_resp = pg_client.post(
            "/api/v1/organizations",
            json={"name": "PG Live Org", "slug": f"pg-live-{os.getpid()}"},
            headers=hdrs,
        )
        assert org_resp.status_code == 201
        org_id = org_resp.json()["id"]
        assert any(o["id"] == org_id for o in pg_client.get("/api/v1/organizations", headers=hdrs).json())

        # Worker isolation check: running Org A job under Org B tenant id returns not_found
        sf_pg = pg_app.state.session_factory
        with sf_pg() as db:
            set_tenant_context(db, org_id)
            job = enqueue_tenant_job(db, org_id, "unknown_noop", {}, idempotency_key="pg-rls-job")
            db.commit()
            job_id = job.id

        assert process_single_job(sf_pg, job_id, "org-rls-b") == "not_found"
        pg_app.state.engine.dispose()
