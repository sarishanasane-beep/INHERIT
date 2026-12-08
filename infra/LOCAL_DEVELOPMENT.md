# INHERIT — Local Development and Staging Readiness Guide

## 1. Local Development Without Docker

Because `docker`, `psql`, and `redis-server` are not required for initial local development:

1. **Backend API (`D:\Projects\INHERIT`):**
   ```powershell
   .\.venv\Scripts\Activate.ps1
   Copy-Item .env.example .env
   python -m alembic upgrade head
   python -m uvicorn backend.app.main:app --reload --port 8000
   ```
   By default in `development` mode, `DATABASE_URL` defaults to SQLite (`sqlite:///./inherit_dev.db`) and `AI_PROVIDER_MODE=mock`.

2. **Optional Local Seed Data:**
   ```powershell
   python scripts/seed_dev_db.py
   ```

3. **Frontend (`D:\Projects\INHERIT\frontend`):**
   ```powershell
   npm install
   npm run dev
   ```
   Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

## 2. Staging / PostgreSQL Setup

For staging and production, PostgreSQL 15+ is mandatory:
1. Configure `DATABASE_URL=postgresql+psycopg://<user>:<pass>@<host>:5432/<db>` and `INHERIT_ENV=staging`.
2. Run `python -m alembic upgrade head` (applies `20261209_0001_initial_schema` and `20261209_0002_postgresql_rls`).
3. Configure managed OIDC/JWKS settings (`AUTH_PROVIDER_MODE=oidc_jwks`, `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`). `dev-login` is automatically disabled in `staging` and `production`.
4. Configure object storage (`S3` adapter) rather than local disk storage.
5. Run the background worker (`python -m worker.runner` or container entrypoint).
