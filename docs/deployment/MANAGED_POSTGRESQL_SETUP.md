# INHERIT — Managed PostgreSQL 16 Staging Setup & RLS Hardening

## 1. Strict Role Separation (Non-Negotiable)

Never run `backend` or `worker` as the PostgreSQL superuser (`postgres`) or migration owner role (`inherit_migrator`), because `BYPASSRLS` or table-ownership superuser privileges defeat Row-Level Security if misconfigured. Notice INHERIT applies **`FORCE ROW LEVEL SECURITY`** on all tenant tables (`0002_postgresql_rls.py`).

Run migrations with **`inherit_migrator`** (schema owner) and run application/worker containers with **`inherit_app`**:

```sql
-- Run once as cluster admin / superuser during initial DB provisioning:
CREATE ROLE inherit_migrator LOGIN PASSWORD '<STRONG_MIGRATOR_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE inherit_app LOGIN PASSWORD '<STRONG_APP_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

CREATE DATABASE inherit OWNER inherit_migrator;
\c inherit

GRANT ALL ON SCHEMA public TO inherit_migrator;
GRANT USAGE ON SCHEMA public TO inherit_app;

-- Ensure tables created by inherit_migrator are usable by inherit_app:
ALTER DEFAULT PRIVILEGES FOR ROLE inherit_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO inherit_app;
ALTER DEFAULT PRIVILEGES FOR ROLE inherit_migrator IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO inherit_app;
```

---

## 2. TLS, Pooling & Timeout Configuration

Configure `DATABASE_URL` with TLS enabled:
```text
postgresql+psycopg://inherit_app:<PASSWORD>@<HOST>:5432/inherit?sslmode=require
```

[create_db_engine](file:///D:/Projects/INHERIT/backend/app/db/session.py) applies safe production defaults for PostgreSQL URLs (automatically bypassed for SQLite):
- `pool_pre_ping=True`
- `DB_POOL_SIZE` (default `10`), `DB_MAX_OVERFLOW` (default `10`), `DB_POOL_TIMEOUT_SECONDS` (default `30`), `DB_POOL_RECYCLE_SECONDS` (default `1800`)
- `connect_timeout` (`DB_CONNECT_TIMEOUT_SECONDS`, default `10`)
- `options="-c statement_timeout=<DB_STATEMENT_TIMEOUT_MS>"` (default `15000` ms)

> [!WARNING]
> **PgBouncer / Transaction Pooler Caution:** Some managed transaction poolers (e.g., PgBouncer in `transaction` mode) reject startup `options=-c statement_timeout=...` parameters or interfere with connection-level settings. Prefer a **direct TLS endpoint** or **session-mode pooler** unless transaction-mode compatibility with `set_config('app.current_organization_id', ..., true)` and startup options is explicitly verified on the target host.

---

## 3. Migrations & Smoke Verification

Run migrations before rolling backend/worker revisions:
```bash
DATABASE_URL="postgresql+psycopg://inherit_migrator:<PW>@<HOST>:5432/inherit?sslmode=require" \
  alembic -c alembic.ini upgrade head
```

Confirm runtime role privileges on `inherit_app`:
```sql
SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;
-- Expected: inherit_app | false | false
```

Enable managed daily snapshots + **Point-In-Time Recovery (PITR)** on the PostgreSQL 16 instance before admitting pilot users.
