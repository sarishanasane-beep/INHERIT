-- Disposable local Docker Compose initialization script.
-- Creates the restricted application runtime role (NOSUPERUSER NOBYPASSRLS)
-- and ensures future tables created by inherit_admin during Alembic migrations
-- are accessible to inherit_app under PostgreSQL FORCE ROW LEVEL SECURITY.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'inherit_app') THEN
        CREATE ROLE inherit_app LOGIN PASSWORD 'local_compose_app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO inherit_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO inherit_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO inherit_app;
