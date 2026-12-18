"""PostgreSQL RLS verification suite (executes when TEST_DATABASE_URL is configured).

Important: Never falls back to SQLite. If TEST_DATABASE_URL is not configured as a
PostgreSQL URL, live RLS tests skip explicitly rather than faking RLS coverage.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.db.session import (
    clear_tenant_context,
    resolve_postgresql_test_url,
    set_tenant_context,
    set_user_context,
)
from backend.app.main import create_app
from worker.runner import enqueue_tenant_job, process_single_job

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
    assert "scan_status" in sql
    assert "scan_checksum" in sql
    assert "UPDATE documents SET scan_checksum = checksum" in sql
    for table in (
        *TENANT_TABLES,
        "source_chunks",
        "project_repositories",
        "repository_sync_runs",
        "repository_commits",
        "repository_pull_requests",
        "repository_changed_files",
        "contribution_links",
    ):
        assert f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;' in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;' in sql


def test_require_pg_rls_rejects_missing_or_sqlite_url(monkeypatch) -> None:
    """INHERIT_REQUIRE_PG_RLS=1 must fail closed when URL is missing, SQLite, invalid, or cached."""
    # 1. Pure validation layer rejects missing, SQLite, non-PG, and invalid PG URLs
    with pytest.raises(ValueError, match="INHERIT_REQUIRE_PG_RLS=1 requires TEST_DATABASE_URL"):
        resolve_postgresql_test_url(test_database_url="", require_pg_rls=True)
    with pytest.raises(ValueError, match="PostgreSQL URL"):
        resolve_postgresql_test_url(test_database_url="sqlite:///./local.db", require_pg_rls=True)
    with pytest.raises(ValueError, match="PostgreSQL URL"):
        resolve_postgresql_test_url(test_database_url="mysql://user:pass@localhost:3306/db", require_pg_rls=True)
    with pytest.raises(ValueError, match="Invalid PostgreSQL TEST_DATABASE_URL"):
        resolve_postgresql_test_url(test_database_url="postgresql:///nohost", require_pg_rls=True)

    # 2. Pure validation layer accepts valid PostgreSQL URL format
    valid_pg = "postgresql+psycopg://postgres:postgres@localhost:5432/inherit_test"
    assert resolve_postgresql_test_url(test_database_url=valid_pg, require_pg_rls=True) == valid_pg

    # 3. Cached get_settings() must NOT allow invalid env to silently pass when TEST_DATABASE_URL is cleared
    get_settings.cache_clear()
    monkeypatch.setenv("TEST_POSTGRES_URL", valid_pg)
    cached = get_settings()
    assert cached.test_postgres_url == valid_pg

    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("TEST_POSTGRES_URL", raising=False)
    monkeypatch.setenv("INHERIT_REQUIRE_PG_RLS", "1")
    with pytest.raises(pytest.fail.Exception, match="INHERIT_REQUIRE_PG_RLS=1 requires TEST_DATABASE_URL"):
        test_live_postgresql_rls_non_superuser_isolation()

    # 4. SQLite URL in env also causes live test entrypoint to fail closed when CI flag is set
    monkeypatch.setenv("TEST_DATABASE_URL", "sqlite:///./forbidden_fallback.db")
    with pytest.raises(pytest.fail.Exception, match="PostgreSQL URL"):
        test_live_postgresql_rls_non_superuser_isolation()
    get_settings.cache_clear()


def test_live_postgresql_rls_non_superuser_isolation() -> None:
    """Verify migrations, NOBYPASSRLS enforcement across domain tables, pooling, API, and worker."""
    try:
        test_postgres_url = resolve_postgresql_test_url()
    except ValueError as exc:
        pytest.fail(str(exc))
    if test_postgres_url is None:
        pytest.skip("TEST_DATABASE_URL not set: live PostgreSQL RLS verification requires PostgreSQL 15+.")

    # 1. Run Alembic migrations against dedicated PostgreSQL test DB (base -> head -> verify 0005 -> downgrade 0004 -> upgrade head)
    env = dict(os.environ)
    env["DATABASE_URL"] = test_postgres_url
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
    current_proc = subprocess.run(
        [sys.executable, "-m", "alembic", "current"], env=env, capture_output=True, text=True, check=True
    )
    assert current_proc.stdout.strip().splitlines()[-1].strip() == "20261218_0012 (head)"

    admin_engine = create_engine(test_postgres_url, pool_pre_ping=True)
    with admin_engine.begin() as conn:
        # Verify migration 0005 columns & defaults in information_schema
        col_rows = conn.execute(
            text(
                "SELECT table_name, column_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name IN ('documents', 'document_versions') "
                "AND column_name IN ('scan_status', 'scan_engine', 'scan_signature', 'scan_checksum', 'scan_checked_at')"
            )
        ).all()
        col_map = {(t, c): (nullable, default) for t, c, nullable, default in col_rows}
        for tbl in ("documents", "document_versions"):
            assert col_map[(tbl, "scan_status")][0] == "NO"
            assert "clean" in str(col_map[(tbl, "scan_status")][1])
            assert (tbl, "scan_checksum") in col_map
            assert (tbl, "scan_engine") in col_map
            assert (tbl, "scan_signature") in col_map
            assert (tbl, "scan_checked_at") in col_map

        # Seed a baseline org/project as admin, then downgrade 0005 -> 0004 to verify pre-0005 upgrade backfill
        conn.execute(
            text(
                "INSERT INTO users (id, external_subject, email, display_name, is_active, created_at, updated_at) "
                "VALUES ('u-mig-pre', 'sub-mig-pre', 'migpre@example.com', 'Mig Pre', true, now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )
        conn.execute(
            text(
                "INSERT INTO organizations (id, name, slug, owner_user_id, ai_daily_token_limit, created_at, updated_at) "
                "VALUES ('org-mig-pre', 'Mig Pre Org', 'mig-pre-org', 'u-mig-pre', 100000, now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )
        conn.execute(
            text(
                "INSERT INTO projects (id, organization_id, name, slug, description, goals, tech_stack, status, created_by_user_id, created_at, updated_at) "
                "VALUES ('proj-mig-pre', 'org-mig-pre', 'Mig Pre Proj', 'mig-pre-proj', '', '', '', 'active', 'u-mig-pre', now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )

    # Downgrade 0005 -> 0004, insert pre-0005 document row, then upgrade back to head (0005)
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "20261209_0004"], env=env, check=True)
    with admin_engine.begin() as conn:
        rem_cols = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'documents' AND column_name = 'scan_status'"
            )
        ).all()
        assert rem_cols == [], "Downgrade to 0004 must drop 0005 scan columns"
        conn.execute(
            text(
                "INSERT INTO documents (id, organization_id, project_id, title, description, document_type, uploaded_by_user_id, current_version, mime_type, file_size, checksum, storage_key, processing_status, created_at, updated_at) "
                "VALUES ('doc-mig-pre', 'org-mig-pre', 'proj-mig-pre', 'Pre0005', '', 'technical_doc', 'u-mig-pre', 1, 'text/plain', 12, 'sha-pre-0005', 'key-pre', 'processed', now(), now()) "
                "ON CONFLICT (id) DO NOTHING"
            )
        )

    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
    with admin_engine.begin() as conn:
        backfilled = conn.execute(
            text("SELECT scan_status, scan_checksum FROM documents WHERE id = 'doc-mig-pre'")
        ).one()
        assert backfilled == ("clean", "sha-pre-0005")

    # Verify full 0005 -> 0003 -> head migration chain also succeeds cleanly
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "20261209_0003"], env=env, check=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)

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
        for table in (*TENANT_TABLES, "source_chunks"):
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

    parsed = urlparse(test_postgres_url)
    netloc = f"inherit_app_rls_test:inherit_rls_test_pw@{parsed.hostname}"
    if parsed.port:
        netloc += f":{parsed.port}"
    app_url = urlunparse(parsed._replace(netloc=netloc))
    app_engine = create_engine(app_url, pool_size=1, max_overflow=0)
    SessionLocal = sessionmaker(bind=app_engine)

    # Verify role privileges AND PostgreSQL version directly on the actual restricted app_engine connection
    with SessionLocal() as db:
        pg_ver = str(db.execute(text("SELECT version()")).scalar_one())
        assert "PostgreSQL" in pg_ver
        cur_user, is_super, has_bypass = db.execute(
            text(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        assert cur_user == "inherit_app_rls_test"
        assert cur_user != "postgres"
        assert is_super is False
        assert has_bypass is False
        print(f"PG_APP_ROLE=({cur_user}, rolsuper={is_super}, rolbypassrls={has_bypass})")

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
                "INSERT INTO documents (id, organization_id, project_id, title, description, document_type, uploaded_by_user_id, current_version, mime_type, file_size, checksum, storage_key, processing_status, parse_status, extraction_status, chunk_count, created_at, updated_at) "
                "VALUES ('doc-rls-a', 'org-rls-a', 'proj-rls-a', 'Doc A', '', 'technical_doc', 'u-rls-a', 1, 'text/plain', 10, 'chk', 'key-a', 'processed', 'parsed', 'completed', 1, now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO document_versions (id, organization_id, project_id, document_id, version_number, storage_key, checksum, file_size, extracted_text, parse_status, extraction_status, chunk_count, uploaded_by_user_id, created_at, updated_at) "
                "VALUES ('dv-rls-a', 'org-rls-a', 'proj-rls-a', 'doc-rls-a', 1, 'key-a', 'chk', 10, 'Claim A chunk body', 'parsed', 'completed', 1, 'u-rls-a', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO source_records (id, organization_id, project_id, source_type, title, content, version, origin, external_ref, access_scope, processing_status, created_at, updated_at) "
                "VALUES ('src-rls-a', 'org-rls-a', 'proj-rls-a', 'technical_doc', 'Doc A (v1)', 'Claim A chunk body', '1', 'observed_in_record', 'doc-rls-a', 'project', 'ready', now(), now()) ON CONFLICT (id) DO NOTHING"
            )
        )
        db.execute(
            text(
                "INSERT INTO source_chunks (id, organization_id, project_id, document_id, document_version_id, source_id, chunk_index, content, content_checksum, start_char, end_char, token_estimate, parser_version, chunker_version, created_at, updated_at) "
                "VALUES ('chk-rls-a', 'org-rls-a', 'proj-rls-a', 'doc-rls-a', 'dv-rls-a', 'src-rls-a', 0, 'Claim A chunk body', 'chk-sum-a', 0, 18, 4, '1.0.0', '1.0.0', now(), now()) ON CONFLICT (id) DO NOTHING"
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

    # Matrix check 1: Missing, empty, and invalid tenant/user context fail closed across all core tables
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            set_tenant_context(db, "")
        with pytest.raises(ValueError):
            set_user_context(db, "   ")
        for tbl in (
            "projects",
            "tasks",
            "documents",
            "source_records",
            "source_chunks",
            "knowledge_facts",
            "technical_decisions",
            "handovers",
            "member_knowledge_cards",
            "organization_members",
            "notifications",
        ):
            assert db.execute(text(f"SELECT count(*) FROM {tbl}")).scalar_one() == 0

        # Empty-string and bogus org context also return 0 rows
        db.execute(text("SELECT set_config('app.current_organization_id', '', true)"))
        assert db.execute(text("SELECT count(*) FROM projects")).scalar_one() == 0
        db.execute(text("SELECT set_config('app.current_organization_id', 'invalid-org-999', true)"))
        assert db.execute(text("SELECT count(*) FROM projects")).scalar_one() == 0
        db.rollback()

    # Matrix check 2: Correct Org A access vs Pooled Org B read/write/update/delete isolation
    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-a")
        assert (
            db.execute(text("SELECT id FROM projects WHERE id = 'proj-rls-a'")).scalar_one()
            == "proj-rls-a"
        )
        db.rollback()

    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-b")
        for tbl in (
            "projects",
            "tasks",
            "documents",
            "source_records",
            "source_chunks",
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
        # Cross-tenant INSERT rejected by RLS WITH CHECK (including source_chunks)
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "INSERT INTO tasks (id, organization_id, project_id, title, description, status, priority, creator_user_id, created_at, updated_at) "
                    "VALUES ('bad-write', 'org-rls-a', 'proj-rls-a', 'Bad', '', 'to_do', 'medium', 'u-rls-b', now(), now())"
                )
            )
        db.rollback()
        set_tenant_context(db, "org-rls-b")
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "INSERT INTO source_chunks (id, organization_id, project_id, source_id, chunk_index, content, content_checksum, start_char, end_char, token_estimate, parser_version, chunker_version, created_at, updated_at) "
                    "VALUES ('bad-chk', 'org-rls-a', 'proj-rls-a', 'src-rls-a', 99, 'Cross tenant', 'chk', 0, 12, 3, '1.0.0', '1.0.0', now(), now())"
                )
            )
        db.rollback()

    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-b")
        upd = db.execute(text("UPDATE projects SET name = 'Hacked' WHERE id = 'proj-rls-a'"))
        assert upd.rowcount == 0
        dlt = db.execute(text("DELETE FROM projects WHERE id = 'proj-rls-a'"))
        assert dlt.rowcount == 0
        chk_upd = db.execute(
            text("UPDATE source_chunks SET content = 'Tampered' WHERE id = 'chk-rls-a'")
        )
        assert chk_upd.rowcount == 0
        chk_dlt = db.execute(text("DELETE FROM source_chunks WHERE id = 'chk-rls-a'"))
        assert chk_dlt.rowcount == 0
        db.commit()

    # Rollback + single-connection pool cleanup check on PostgreSQL
    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-a")
        db.execute(
            text(
                "INSERT INTO tasks (id, organization_id, project_id, title, description, status, priority, creator_user_id, created_at, updated_at) "
                "VALUES ('pg-rollback-task', 'org-rls-a', 'proj-rls-a', 'Rollback Task', '', 'to_do', 'medium', 'u-rls-a', now(), now())"
            )
        )
        db.rollback()
        clear_tenant_context(db)
        assert db.in_transaction() is False

    with SessionLocal() as db:
        set_tenant_context(db, "org-rls-b")
        assert db.execute(text("SELECT count(*) FROM tasks WHERE id = 'pg-rollback-task'")).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM tasks WHERE organization_id = 'org-rls-a'")).scalar_one() == 0
        db.rollback()
        set_tenant_context(db, "org-rls-a")
        assert db.execute(text("SELECT count(*) FROM tasks WHERE id = 'pg-rollback-task'")).scalar_one() == 0
        assert db.execute(text("SELECT name FROM projects WHERE id = 'proj-rls-a'")).scalar_one() == "A"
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
        set_tenant_context(db, "org-rls-a")
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO source_chunks (id, organization_id, project_id, source_id, chunk_index, content, content_checksum, start_char, end_char, token_estimate, parser_version, chunker_version, created_at, updated_at) "
                    "VALUES ('bad-chk-fk', 'org-rls-a', 'proj-rls-b', 'src-rls-a', 7, 'Cross FK chunk', 'chk', 0, 14, 3, '1.0.0', '1.0.0', now(), now())"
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

    # Matrix check 6: Full FastAPI (uncommitted flush + audit/notif + private AI) & Worker under NOBYPASSRLS
    run_tag = uuid.uuid4().hex[:12]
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
        # Prove FastAPI app's own SQLAlchemy engine runs as the restricted NOBYPASSRLS role
        with pg_app.state.session_factory() as verify_db:
            api_user, api_super, api_bypass = verify_db.execute(
                text(
                    "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
                )
            ).one()
            assert api_user == "inherit_app_rls_test"
            assert api_super is False
            assert api_bypass is False

        pg_client = TestClient(pg_app)

        login_resp = pg_client.post(
            "/api/v1/auth/dev-login",
            json={"email": f"pguser-{run_tag}@example.com", "display_name": "PG User"},
        )
        assert login_resp.status_code == 200, login_resp.text
        pguser_id = login_resp.json()["user_id"]
        hdrs = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        member2_email = f"pgmember2-{run_tag}@example.com"
        login2 = pg_client.post(
            "/api/v1/auth/dev-login",
            json={"email": member2_email, "display_name": "PG Member Two"},
        )
        assert login2.status_code == 200, login2.text
        pgmember2_id = login2.json()["user_id"]
        hdrs2 = {"Authorization": f"Bearer {login2.json()['access_token']}"}

        # Org B user must never read PG Live Org's project
        login_b = pg_client.post(
            "/api/v1/auth/dev-login",
            json={"email": f"pgother-{run_tag}@example.com", "display_name": "PG Other Org"},
        )
        assert login_b.status_code == 200, login_b.text
        hdrs_b = {"Authorization": f"Bearer {login_b.json()['access_token']}"}

        org_resp = pg_client.post(
            "/api/v1/organizations",
            json={"name": f"PG Live Org {run_tag}", "slug": f"pg-live-{run_tag}"},
            headers=hdrs,
        )
        assert org_resp.status_code == 201, f"status={org_resp.status_code} body={org_resp.text}"
        org_id = org_resp.json()["id"]
        assert any(o["id"] == org_id for o in pg_client.get("/api/v1/organizations", headers=hdrs).json())

        mem_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"email": member2_email, "role": "org_member"},
            headers=hdrs,
        )
        assert mem_resp.status_code == 201, f"status={mem_resp.status_code} body={mem_resp.text}"
        proj_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/projects",
            json={"name": f"PG Live Proj {run_tag}", "slug": f"pg-proj-{run_tag}"},
            headers=hdrs,
        )
        assert proj_resp.status_code == 201, f"status={proj_resp.status_code} body={proj_resp.text}"
        proj_id = proj_resp.json()["id"]

        pm_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
            json={"user_id": pgmember2_id, "role": "member"},
            headers=hdrs,
        )
        assert pm_resp.status_code == 201, f"status={pm_resp.status_code} body={pm_resp.text}"
        # Same-org user notification read & dirty update commit under NOBYPASSRLS
        notifs2 = pg_client.get("/api/v1/notifications", headers=hdrs2)
        assert notifs2.status_code == 200, notifs2.text
        assert len(notifs2.json()) == 1
        notif_id = notifs2.json()[0]["id"]
        assert pg_client.post(f"/api/v1/notifications/{notif_id}/read", headers=hdrs2).status_code == 200

        # Tenant write & cross-org isolation via HTTP
        task_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
            json={"title": f"PG Task {run_tag}", "description": "Persisted under NOBYPASSRLS"},
            headers=hdrs,
        )
        assert task_resp.status_code == 201, task_resp.text
        assert (
            pg_client.get(
                f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks", headers=hdrs_b
            ).status_code
            == 404
        )

        # Private AI conversation stays isolated from same-org project member (messages + citations)
        ask_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
            json={"question": "What does PG Task persist?"},
            headers=hdrs,
        )
        assert ask_resp.status_code == 201, ask_resp.text
        convo_id = ask_resp.json()["conversation_id"]
        assert (
            pg_client.get(
                f"/api/v1/organizations/{org_id}/projects/{proj_id}/conversations/{convo_id}/messages",
                headers=hdrs2,
            ).status_code
            == 403
        )
        assert (
            pg_client.get(
                f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/conversations/{convo_id}/citations/{task_resp.json()['id']}",
                headers=hdrs2,
            ).status_code
            == 403
        )

        # Upload a source document, verify persisted source_chunks under NOBYPASSRLS, and check worker isolation
        up_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents",
            files={"file": ("pg_spec.md", b"PostgreSQL RLS uses transaction-local GUCs.", "text/markdown")},
            headers=hdrs,
        )
        assert up_resp.status_code == 201, up_resp.text
        pg_doc_id = up_resp.json()["id"]
        chunks_ok = pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents/{pg_doc_id}/chunks",
            headers=hdrs,
        )
        assert chunks_ok.status_code == 200 and len(chunks_ok.json()) >= 1
        assert (
            pg_client.get(
                f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents/{pg_doc_id}/chunks",
                headers=hdrs_b,
            ).status_code
            == 404
        )
        sources = pg_client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/sources", headers=hdrs
        ).json()
        source_id = sources[0]["id"]

        sf_pg = pg_app.state.session_factory
        with sf_pg() as db:
            set_tenant_context(db, org_id)
            job = enqueue_tenant_job(
                db,
                org_id,
                "extract_source_knowledge",
                {"actor_user_id": pguser_id, "source_id": source_id},
                project_id=proj_id,
                idempotency_key=f"pg-rls-job-{run_tag}",
            )
            db.commit()
            job_id = job.id

        assert process_single_job(sf_pg, job_id, "org-rls-b", settings=cfg) == "not_found"
        assert process_single_job(sf_pg, job_id, org_id, settings=cfg) == "succeeded"

        # Prompt 15 GitHub Contribution Intelligence RLS verification under NOBYPASSRLS
        repo_resp = pg_client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/github/repositories",
            json={"repo_url": "https://github.com/octocat-org/rls-repo", "branch": "main"},
            headers=hdrs,
        )
        assert repo_resp.status_code == 201, repo_resp.text
        assert (
            pg_client.get(
                f"/api/v1/organizations/{org_id}/projects/{proj_id}/github/repositories",
                headers=hdrs_b,
            ).status_code
            == 404
        )
        assert (
            pg_client.get(
                f"/api/v1/organizations/{org_id}/projects/{proj_id}/github/contributions",
                headers=hdrs_b,
            ).status_code
            == 404
        )
        pg_app.state.engine.dispose()
        app_engine.dispose()
        admin_engine.dispose()
