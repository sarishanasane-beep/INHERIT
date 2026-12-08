# INHERIT

**INHERIT** is an AI-powered project knowledge continuity and team handover SaaS platform.

> **Primary philosophy:** *Team members may change, but the project's accumulated knowledge should never be lost.*

## Architecture & Repository Layout

- `backend/app/` — FastAPI modular monolith (`/api/v1`), Pydantic v2 schemas, SQLAlchemy 2 ORM models, tenant-scoped repositories, security/RBAC, AI provider abstractions, Knowledge Engine, and Handover Engine
- `backend/migrations/` — Alembic versioned schema migrations (`20261209_0001_initial_schema`, `20261209_0002_postgresql_rls`)
- `worker/` — Tenant-aware background job runner sharing domain services
- `frontend/` — React + TypeScript + Vite + Tailwind CSS + TanStack Query SPA
- `scripts/` — Phase 0 deterministic validation spike (`phase0_spike.py`) and local seed script (`seed_dev_db.py`)
- `docs/` — Master specification (`docs/product/INHERIT.docx`), architecture docs, ADRs, testing & build reports
- `infra/` — Local development and backup/recovery documentation

## Local Setup & Running Locally

### 1. Backend (`D:\Projects\INHERIT`)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m alembic upgrade head
python scripts/seed_dev_db.py
python -m uvicorn backend.app.main:app --reload --port 8000
```

### 2. Frontend (`D:\Projects\INHERIT\frontend`)
```powershell
npm install
npm run dev
```
Visit `http://localhost:5173`. Sign in via the local Dev Auth screen (disabled automatically in `staging`/`production`).

### 3. Automated Verification
```powershell
# Backend tests (from repo root)
.\.venv\Scripts\python.exe -m pytest -v

# Phase 0 deterministic spike
.\.venv\Scripts\python.exe scripts/phase0_spike.py

# Frontend tests & production build (from frontend/)
npm test
npm run build
```

## Governing Specification
- [docs/product/INHERIT.docx](docs/product/INHERIT.docx) (Master Specification v3.0)
