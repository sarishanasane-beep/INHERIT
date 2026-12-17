# INHERIT

**INHERIT** is an AI-powered project knowledge continuity and team handover SaaS platform.

> **Primary philosophy:** *Team members may change, but the project's accumulated knowledge should never be lost.*

## Architecture & Repository Layout

- `backend/app/` — FastAPI modular monolith (`/api/v1`), Pydantic v2 schemas, SQLAlchemy 2 ORM models, deterministic multi-format ingestion (`backend/app/ingestion/`), SSRF-safe public GitHub Contribution Intelligence & static Code Map (`backend/app/integrations/`, `services/github_sync_service.py`), tenant-scoped repositories, security/RBAC, AI assistant orchestration (`ai/assistant/`), Knowledge Engine, and Handover & Onboarding Intelligence Engine (`services/handover_intelligence.py`, `services/handover_service.py`)
- `backend/migrations/` — Alembic versioned schema migrations (`20261209_0001_initial_schema` through `20261214_0009_handover_onboarding_intelligence`)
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

# Frontend tests, production build & Playwright browser E2E suite (from frontend/)
npm test
npm run build
npx playwright test --reporter=list
```

## Key Documentation
- [Governing Specification (INHERIT.docx)](docs/product/INHERIT.docx)
- [Demo Environment & Walkthrough](docs/DEMO_ENVIRONMENT.md)
- [End-to-End Test Strategy](docs/testing/END_TO_END_TEST_STRATEGY.md)
- [Performance Baseline](docs/testing/PERFORMANCE_BASELINE.md)
- [PostgreSQL CI Results](docs/testing/POSTGRESQL_CI_RESULTS.md)
- [Backup & Recovery](docs/BACKUP_AND_RECOVERY.md)
- [Private Beta Plan](docs/PRIVATE_BETA_PLAN.md)
- [Autonomous Product Completion Report](docs/AUTONOMOUS_PRODUCT_COMPLETION_REPORT.md)
