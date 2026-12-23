<div align="center">

# INHERIT

**Team members may change. Project knowledge shouldn't disappear.**

INHERIT is a project knowledge continuity platform that helps teams preserve accumulated knowledge, understand project context, identify risks, and onboard incoming members through evidence-backed AI assistance.

[![CI](https://github.com/sarishanasane-beep/INHERIT/actions/workflows/ci.yml/badge.svg)](https://github.com/sarishanasane-beep/INHERIT/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![React 18](https://img.shields.io/badge/React-18.3-61DAFB?logo=react&logoColor=0B1120)
![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)
![PostgreSQL 16+](https://img.shields.io/badge/PostgreSQL-16%2B-4169E1?logo=postgresql&logoColor=white)
![Version](https://img.shields.io/badge/version-0.2.0-475569)

[Repository](https://github.com/sarishanasane-beep/INHERIT) · [Getting Started](#getting-started) · [Architecture](#product-architecture) · [Documentation](docs/README.md) · [Issues](https://github.com/sarishanasane-beep/INHERIT/issues)

</div>

---

## Table of Contents

- [The Problem](#the-problem)
- [The Solution](#the-solution)
- [Core Features](#core-features)
- [Product Architecture](#product-architecture)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Environment Configuration](#environment-configuration)
- [Testing & Quality Verification](#testing--quality-verification)
- [Security & Engineering Safeguards](#security--engineering-safeguards)
- [Status, Known Limitations & Roadmap](#status-known-limitations--roadmap)
- [Screenshots & Product Experience](#screenshots--product-experience)
- [Contributing & License](#contributing--license)

---

## The Problem

Engineering and product teams continuously generate critical context—why an architecture was chosen, what failed before, which tasks are blocked, and who owns each part of a codebase. When people change teams or leave:

- **Knowledge disappears** with outgoing members instead of staying with the project.
- **Decisions get buried** in fragmented chats, pull requests, and uploaded documents.
- **New members struggle** to reconstruct project history and current state safely.
- **Ownership and dependencies become unclear**, creating single-point-of-failure risks.
- **Teams repeatedly rediscover** information that was already solved or decided.

## The Solution

INHERIT treats project continuity as a structured, auditable lifecycle rather than an ad-hoc chat log:

```text
Connect → Reconstruct → Verify → Understand → Detect → Recommend → Act → Handover
```

| Stage | Purpose |
| :--- | :--- |
| **Connect** | Create multi-tenant organizations and projects, upload project documents, and link public GitHub repositories. |
| **Reconstruct** | Parse documents deterministically (preserving XML order and table context) and synchronize bounded GitHub commits, PRs, and files into a static Code Map. |
| **Verify** | Track source provenance, inspect extracted chunks, and run human review over extracted knowledge facts with span highlighting. |
| **Understand** | Query an AI assistant in **Project Intelligence** mode (evidence-backed with citation validation and abstention) or **General AI** mode (no project evidence retrieved). |
| **Detect** | Evaluate deterministic project health, knowledge risks, bus-factor/ownership signals, and cross-item dependencies. |
| **Recommend** | Surface prioritized recommendations and proactive alerts tied to project evidence. |
| **Act** | Manage tasks, decisions, open questions, and auditable conversation workflows directly inside the workspace. |
| **Handover** | Generate versioned Handover records and Member Knowledge Cards, manage time-bound access grants, and guide incoming members through Day 1 and Week 1 onboarding. |

---

## Core Features

All capabilities below exist in the repository codebase. Verification status is distinguished explicitly where external services are involved.

| Capability | Status | Summary |
| :--- | :--- | :--- |
| **Multi-tenant project workspaces** | Implemented & tested | Organizations, projects, role-based access control (RBAC), and PostgreSQL Row-Level Security (`FORCE RLS`). |
| **Knowledge ingestion & provenance** | Implemented & tested | Bounded parsing for PDF, DOCX (XML-order with table context), CSV, Markdown, and TXT; chunk inspection, duplicate handling, and human review with span highlights. |
| **AI Assistant (dual modes)** | Implemented & tested *(mock default)* | Locked per-conversation **General AI** and **Project Intelligence** modes, private vs. shared threads, idempotency, rename/delete, and auditable edit-and-resend / regenerate flows. |
| **Evidence-backed answers & citation validation** | Implemented & tested | Multi-chunk keyword retrieval with section/phrase ranking, context-budgeted evidence packs, citation ID validation, and abstention when evidence is missing. |
| **GitHub contribution intelligence** | Implemented & tested *(public repos, bounded)* | SSRF-safe public GitHub sync with ETag-aware recovery, retry-safe partial-commit handling, commit/PR/file timelines, and manual/suggested link confirmation. |
| **Code Map** | Implemented & tested | Component-level map built from synchronized repository activity with filtering and links to project knowledge. |
| **Project health & risk detection** | Implemented & tested | Deterministic health scoring and knowledge risk engine (`backend/app/services/risk_engine.py`, `health_engine.py`). |
| **Dependency intelligence** | Implemented & tested | Deterministic dependency analysis across tasks, components, decisions, and risks (`dependency_engine.py`). |
| **Proactive alerts & recommendations** | Implemented & tested | Prioritized recommendations and alerts lifecycle backed by migration `20261218_0012` (`recommendation_engine.py`, `alert_engine.py`). |
| **Member Knowledge Cards** | Implemented & tested | Structured per-member ownership, contribution, and context summaries supporting team transitions. |
| **Handover workflows** | Implemented & tested | Versioned handovers, disposition tracking, review/approval lifecycle, and revocable access grants. |
| **Incoming member onboarding** | Implemented & tested | Day 1 / Week 1 onboarding views, acknowledgement tracking, and "Ask Previous Owner" Q&A workflows scoped to incoming-member permissions. |
| **Dark & light themes** | Implemented & tested | Persistent semantic CSS token theme system (`ThemeContext.tsx`) with default dark theme and first-paint initialization. |
| **Responsive product interface** | Implemented & tested | Collapsible sidebar, mobile navigation drawer, standardized `PageHeader`, `StatusBadge`, and `EmptyState` components. |

---

## Product Architecture

INHERIT is built as a **modular monolith** sharing one domain layer between the FastAPI API server and the background worker process. Background jobs are persisted in PostgreSQL and claimed atomically by the worker—there is **no Redis or Celery dependency**.

```mermaid
flowchart TB
    Browser["React + TypeScript SPA<br/>(Vite, Tailwind, TanStack Query)"]

    subgraph Backend["FastAPI Modular Monolith (/api/v1)"]
        API["API Routes & Schemas<br/>(core, workspace, knowledge/handover, github)"]
        Auth["Auth & RBAC Middleware<br/>(dev_jwt / oidc_jwks)"]
        Services["Domain Services<br/>(knowledge, risk, health, dependency,<br/>recommendation, alert, handover)"]
        AI["AI Assistant Orchestrator<br/>(retrieval, evidence pack, validation)"]
        Ingest["Ingestion Pipeline<br/>(PDF, DOCX, CSV, MD, TXT)"]
        GH["GitHub Sync Service<br/>(SSRF-safe, ETag, bounded)"]
    end

    Worker["Background Worker<br/>(worker/runner.py — polls DB)"]

    subgraph Data["Persistence & Integrations"]
        PG[("PostgreSQL 16+<br/>SQLAlchemy 2 + Alembic<br/>RLS & FORCE RLS")]
        Storage["Object Storage<br/>(local dev / S3-compatible)"]
        Scan["Malware Scanner<br/>(dev_noop / ClamAV)"]
        AIProv["AI Provider Adapter<br/>(mock default / dev_bharatcode)"]
        GitHubAPI["Public GitHub REST API"]
    end

    Browser -->|REST / JSON + Bearer JWT| API
    API --> Auth
    Auth --> Services
    Services --> AI
    Services --> Ingest
    Services --> GH
    Services --> PG
    Ingest --> Storage
    Ingest --> Scan
    AI --> AIProv
    GH --> GitHubAPI
    Worker --> Services
    Worker --> PG
```

### Key Architectural Decisions

- **Modular monolith with strict tenant isolation:** Every tenant-scoped request and worker task binds the organization/project context via SQLAlchemy sessions and enforces PostgreSQL Row-Level Security (`FORCE RLS`). See [ADR-001](docs/adr/ADR-001-modular-monolith-and-postgresql-rls.md).
- **Deterministic keyword retrieval before embeddings:** Multi-chunk ranking with section-number, heading, and exact-phrase weighting avoids premature vector-database complexity. See [ADR-002](docs/adr/ADR-002-keyword-search-before-embeddings.md).
- **Provider abstraction & fail-closed startup:** `create_app()` in `backend/app/main.py` validates auth, storage, database, malware scanner, and AI provider settings at startup and fails closed on unsafe `staging`/`production` defaults (e.g., SQLite, `dev_jwt`, `dev_noop`, or unguarded dev AI). See [ADR-003](docs/adr/ADR-003-managed-auth-adapter-boundary.md) and [ADR-004](docs/adr/ADR-004-bharatcode-dev-only-and-provider-abstraction.md).
- **Immutable handover versions:** Handover artifacts preserve historical versions and dispositions rather than overwriting context in place. See [ADR-005](docs/adr/ADR-005-immutable-handover-versions-and-dispositions.md).

---

## Technology Stack

Versions reflect `pyproject.toml`, `requirements.txt`, and `frontend/package.json` in this repository.

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React `18.3.1`, TypeScript `5.7.2`, Vite `6.0.3`, Tailwind CSS `3.4.16`, React Router `7.18.8`, TanStack Query `5.62.0`, Zod `4.6.7`, DOMPurify `3.2.0`, Lucide Icons `0.468.0` |
| **Backend** | Python `3.12`, FastAPI `>=0.115,<1`, Uvicorn `>=0.32,<1`, Pydantic `>=2,<3`, `pydantic-settings`, `httpx`, `PyJWT`, `python-multipart`, `python-dotenv` |
| **Database** | PostgreSQL `16+` (CI runs `postgres:16`; local development also verified on `17.12`), SQLAlchemy `>=2,<3`, Alembic `>=1.14,<2`, `psycopg[binary]>=3.2,<4` |
| **Ingestion & Security** | `pypdf>=5,<8`, `python-docx>=1.1,<2`, `defusedxml>=0.7,<1`, optional `boto3` (S3) and `cryptography` (staging extras), ClamAV (`clamav/clamav:1.4` optional Compose profile) |
| **AI & Intelligence** | Internal provider abstraction (`mock` default, `dev_bharatcode` guarded by `ALLOW_DEV_AI_PROVIDER`), deterministic keyword retrieval, structured output validation, citation evaluator |
| **Infrastructure** | Docker (`Dockerfile.backend`, `frontend/Dockerfile`), Docker Compose (`docker-compose.yml`, `docker-compose.staging.yml`), Caddy staging config, optional MinIO & ClamAV profiles, GitHub Actions CI |
| **Testing & Quality** | `pytest>=8,<10` (backend & live PostgreSQL RLS), Vitest `5.1.2`, React Testing Library `16.1.0`, `jsdom`, Playwright `1.65.2` (Chromium E2E) |

---

## Project Structure

```text
INHERIT/
├── backend/
│   ├── app/
│   │   ├── main.py                     # FastAPI app factory, CORS, rate limits, fail-closed startup
│   │   ├── ai/
│   │   │   ├── assistant/              # Orchestrator, evidence pack builder, citation eval
│   │   │   ├── prompts/                # Versioned prompt templates
│   │   │   ├── providers/              # AI provider abstraction (mock, dev_bharatcode)
│   │   │   ├── retrieval/              # Multi-chunk keyword search & ranking
│   │   │   └── validation/             # Structured output & citation validation
│   │   ├── api/v1/                     # core, workspace, knowledge/handover, and github routers
│   │   ├── core/                       # Settings, error handling, structured logging, metrics
│   │   ├── db/                         # SQLAlchemy base and session/RLS helpers
│   │   ├── ingestion/                  # XML-order parsers & deterministic chunking
│   │   ├── integrations/               # SSRF-safe public GitHub client, analysis, object storage
│   │   ├── models/                     # tenancy, collaboration, knowledge, github, handover, ops
│   │   ├── repositories/               # Tenant-scoped data access layer
│   │   ├── schemas/                    # Pydantic request/response schemas
│   │   ├── security/                   # JWT/OIDC auth, RBAC, upload scanning, URL safety
│   │   └── services/                   # Risk, health, dependency, alert, recommendation, handover
│   ├── migrations/
│   │   └── versions/                   # 12 Alembic revisions (20261209_0001 → 20261218_0012)
│   └── tests/                          # 24 pytest modules (unit, API, retrieval, RLS, resilience)
├── worker/
│   └── runner.py                       # Tenant-aware PostgreSQL job-polling worker
├── frontend/
│   ├── e2e/                            # Playwright specs (authorization, intelligence, journeys A–O)
│   └── src/
│       ├── components/                 # PageHeader, StatusBadge, EmptyState, ThemeToggle, Markdown
│       ├── features/
│       │   ├── auth/                   # AuthContext & OIDC callback helpers
│       │   ├── theme/                  # Persistent dark/light ThemeContext
│       │   └── workspace/              # Overview, Tasks, Documents, Knowledge, Assistant,
│       │                               # GitHub, Code Map, Risks, Intelligence, Handover, Onboarding
│       ├── lib/                        # Typed API client & DOMPurify sanitization
│       ├── pages/                      # LoginPage, OidcCallbackPage, WorkspacePage
│       └── styles/index.css            # Semantic design tokens & theme overrides
├── infra/                              # Caddyfile, ClamAV configs, Postgres app-role init SQL
├── scripts/                            # Seed script, Phase 0 spike, backup/recovery, E2E helper
├── docs/                               # Architecture, ADRs, deployment runbooks, testing & reports
├── .github/workflows/ci.yml            # backend-and-rls, frontend, and playwright-e2e jobs
├── docker-compose.yml                  # Local full-stack Compose (optional minio & clamav profiles)
├── docker-compose.staging.yml          # Staging Compose reference
├── Dockerfile.backend                  # Backend & worker container image
├── pyproject.toml                      # Project metadata & pytest configuration
└── requirements.txt                    # Python runtime & test dependencies
```

---

## Getting Started

### Prerequisites

- **Python 3.12** (`requires-python = ">=3.12,<3.13"`)
- **Node.js 22** (matching CI) and `npm`
- **PostgreSQL 16+** (recommended; matches CI and enforces RLS). SQLite is supported only as an explicit local dev fallback and is forbidden in `staging`/`production`.
- **Git**

### Local Development Setup (Windows PowerShell)

#### 1. Clone the repository

```powershell
git clone https://github.com/sarishanasane-beep/INHERIT.git
cd INHERIT
```

#### 2. Set up Python environment and backend dependencies

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

#### 3. Configure environment variables

```powershell
Copy-Item .env.example .env
```

Edit `.env` to match your local PostgreSQL database URL and authentication secret (see [Environment Configuration](#environment-configuration)). Do not commit `.env`.

#### 4. Prepare PostgreSQL and run migrations

Ensure your PostgreSQL service is running and the target database exists (for example, `inherit`), then apply all 12 Alembic migrations and seed sample data:

```powershell
python -m alembic upgrade head
python -m alembic current
python scripts/seed_dev_db.py
```

#### 5. Start the backend API

```powershell
python -m uvicorn backend.app.main:app --reload --port 8000
```

Verify readiness: open `http://localhost:8000/api/v1/ready` (or interactive API docs at `http://localhost:8000/docs`).

*(Optional)* Start the background worker in a separate terminal if you want asynchronous polling enabled independently of in-API dispatch:

```powershell
.\.venv\Scripts\Activate.ps1
python -m worker.runner
```

#### 6. Install frontend dependencies and start the dev server

In a second PowerShell terminal from the repository root:

```powershell
cd frontend
npm install
npm run dev
```

#### Local URLs

| Service | URL |
| :--- | :--- |
| Frontend SPA (Vite dev server) | `http://localhost:5173` |
| Backend API | `http://localhost:8000/api/v1` |
| Readiness check | `http://localhost:8000/api/v1/ready` |
| OpenAPI / Swagger UI | `http://localhost:8000/docs` |

Sign in using the local **Dev Auth** screen (`AUTH_PROVIDER_MODE=dev_jwt`). Dev auth is disabled automatically in `staging` and `production`.

### Optional: Local Docker Compose Stack

The repository includes `docker-compose.yml` for a disposable local stack (`postgres:16-alpine`, `migrate`, `backend`, `worker`, and `frontend` on port `8080`, plus optional `storage` (MinIO) and `security` (ClamAV) profiles):

```powershell
# Core stack (PostgreSQL + migrate + backend + worker + frontend)
docker compose up --build

# Include optional MinIO S3-compatible storage and ClamAV scanner
docker compose --profile storage --profile security up --build
```

When using Compose, the frontend is served at `http://localhost:8080` and the backend API at `http://localhost:8000`. The default Compose passwords are strictly for local disposable containers—never reuse them in staging or production.

---

## Environment Configuration

All supported variables are documented in [`.env.example`](.env.example). Use placeholder values locally and never commit real credentials.

| Category | Key Variables | Notes |
| :--- | :--- | :--- |
| **Core** | `INHERIT_ENV`, `INHERIT_LOG_LEVEL`, `INHERIT_CORS_ORIGINS` | `development \| test \| staging \| production`. Default CORS allows `http://localhost:5173`. |
| **Database** | `DATABASE_URL`, `TEST_POSTGRES_URL`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS`, `DB_POOL_RECYCLE_SECONDS`, `DB_CONNECT_TIMEOUT_SECONDS`, `DB_STATEMENT_TIMEOUT_MS` | PostgreSQL required in staging/production. Note: `DB_POOL_SIZE`/`DB_MAX_OVERFLOW` can be lowered for session-mode poolers. |
| **Authentication** | `AUTH_PROVIDER_MODE`, `AUTH_JWT_SECRET`, `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE` | `dev_jwt` for local dev/test only; `oidc_jwks` required in staging/production. |
| **Object Storage** | `STORAGE_BACKEND`, `LOCAL_STORAGE_ROOT`, `MAX_UPLOAD_BYTES`, `S3_BUCKET`, `S3_REGION`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_KMS_KEY_ID`, `S3_USE_SSL`, `S3_SIGNED_URL_EXPIRY_SECONDS` | `local` for dev/test only; `s3` required in staging/production. |
| **Malware Scanning** | `MALWARE_SCANNER_MODE`, `CLAMAV_HOST`, `CLAMAV_PORT`, `CLAMAV_TIMEOUT_SECONDS`, `CLAMAV_MAX_CONCURRENT_SCANS`, `CLAMAV_QUEUE_WAIT_SECONDS` | `dev_noop` for dev/test only; `clamav` required in staging/production. |
| **Worker** | `WORKER_POLL_INTERVAL_SECONDS` | Database polling interval in seconds (default `2.0`). |
| **AI Provider** | `AI_PROVIDER_MODE`, `ALLOW_DEV_AI_PROVIDER`, `ALLOW_STAGING_MOCK_AI`, `BHARATCODE_API_KEY`, `BHARATCODE_BASE_URL`, `BHARATCODE_MODEL`, `AI_DAILY_TOKEN_LIMIT_PER_ORG` | Default is `mock`. **`mock` mode returns deterministic placeholder responses and does not represent live LLM output.** Live `dev_bharatcode` inference requires `ALLOW_DEV_AI_PROVIDER=true` and valid credentials in local `.env`. |
| **Metrics** | `METRICS_AUTH_TOKEN`, `METRICS_OPERATOR_SUBJECTS` | Protects the operational metrics endpoint. |

---

## Testing & Quality Verification

### Commands

```powershell
# Backend test suite (from repository root, mock AI mode)
$env:AI_PROVIDER_MODE = "mock"
.\.venv\Scripts\pytest.exe -q

# Phase 0 deterministic validation spike
.\.venv\Scripts\python.exe scripts/phase0_spike.py

# Frontend unit/component tests, typecheck & production build (from frontend/)
cd frontend
npm test
npx tsc --noEmit
npm run build

# Playwright end-to-end browser suite (from frontend/)
npx playwright test --reporter=list
```

### Latest Recorded Local Results

These reflect the most recent executed verification runs—not permanent guarantees:

| Suite | Command | Result |
| :--- | :--- | :--- |
| Backend (`pytest`) | `AI_PROVIDER_MODE=mock .\.venv\Scripts\pytest.exe -q` | `118 passed, 1 skipped, 7 warnings` (exit `0`) |
| Frontend (`Vitest`) | `npm test` | `5/5 files, 18/18 tests passed` (exit `0`) |
| TypeScript check | `npx tsc --noEmit` | Passed (exit `0`) |
| Frontend build | `npm run build` | Passed (exit `0`) |
| Playwright E2E | `npx playwright test --reporter=list` | `17 passed` (recorded in Part 21.1 / 21.2; not re-run for this README change) |

*(The single skipped backend test is the live PostgreSQL RLS test when `TEST_DATABASE_URL` / `INHERIT_REQUIRE_PG_RLS=1` is not set locally; GitHub Actions sets `INHERIT_REQUIRE_PG_RLS=1` so CI cannot silently skip it.)*

### GitHub Actions CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs three jobs on pull requests and pushes to `main` / `master`:

1. **`backend-and-rls`** (`ubuntu-24.04`, PostgreSQL `16` service): runs Alembic migrations, idempotent seeding, ClamAV script syntax & signal tests, the full pytest suite with `INHERIT_REQUIRE_PG_RLS=1`, and `scripts/phase0_spike.py`.
2. **`frontend`** (`ubuntu-latest`, Node `22`): runs `npm ci`, `npm test`, and `npm run build`.
3. **`playwright-e2e`** (`ubuntu-24.04`, Chromium): depends on both jobs above and runs the full Playwright browser E2E suite.

---

## Security & Engineering Safeguards

The repository implements the following engineering controls (note: no formal third-party security audit or certification has been performed):

- **Tenant isolation & PostgreSQL RLS:** Organization/project scoping across repositories, API routes, and worker execution, backed by PostgreSQL Row-Level Security (`FORCE RLS`) verified under a restricted `NOBYPASSRLS` role in CI.
- **Fail-closed configuration & RBAC:** Startup checks reject unsafe defaults in `staging`/`production`. Role-based access control restricts project actions, and incoming members remain scoped to permitted onboarding views.
- **Private conversation isolation:** Assistant threads support private vs. shared visibility; private conversations return `403` to other project members.
- **Evidence validation & XSS sanitization:** Project Intelligence validates citation IDs against retrieved source chunks and abstains when evidence is insufficient. Markdown rendering sanitizes output with DOMPurify.
- **Upload & URL safety:** Document uploads enforce size limits, `defusedxml` safe parsing, pluggable malware scanning, and bounded parse time/page/character caps. Public GitHub sync enforces SSRF-safe URL validation and strict byte/request/duration budgets.
- **Worker safety:** Atomic database job claiming prevents duplicate execution across concurrent workers, with transaction rollback handling for failures.
- **Secret hygiene:** `.env` is ignored by Git; API keys, JWT secrets, and tokens are read from environment configuration and excluded from frontend bundles and sanitized provider error logs.

---

## Status, Known Limitations & Roadmap

INHERIT is an actively developed platform at `v0.2.0` (`master`). It has **not** been externally audited or certified for public multi-tenant production launch.

### Implemented & Locally Verified

- Core multi-tenant workspaces, RBAC, and PostgreSQL RLS (12 linear Alembic migrations through `20261218_0012`).
- Multi-format document ingestion, chunk provenance, and human knowledge review.
- Dual-mode AI Assistant (`General AI` and `Project Intelligence`), auditable edit/regenerate flows, and provider resilience improvements.
- Deterministic Project Intelligence engines: Health, Risks, Dependencies, Recommendations, and Proactive Alerts.
- Handover versioning, revocable access grants, Member Knowledge Cards, and incoming-member onboarding.
- Redesigned dark/light theme system and responsive workspace UI.

### Known Limitations

- **Default AI mode is `mock`:** Live inference requires configuring an external provider (currently only the dev-guarded `dev_bharatcode` adapter is implemented). Production-grade managed LLM adapters remain future work.
- **Bounded GitHub sync:** Public repositories only. Default limits cap sync at `20` commits, `15` PRs, `40` files per commit, `8,192` diff bytes per file, and a `1,500,000`-byte soft total budget per run (with a `2 MiB` single-response cap). Large commits are classified `INTENTIONALLY_BOUNDED` rather than silently claiming full diff coverage. See [Part 20.7.6 report](docs/reports/PART_20_7_6_FINAL_GITHUB_RECOVERY_ACCEPTANCE.md).
- **No semantic vector search yet:** Retrieval uses deterministic multi-chunk keyword and structural ranking (`ADR-002`).
- **No external production deployment verified:** Docker Compose, staging Caddy/ClamAV configs, and runbooks exist as reference artifacts; no live multi-tenant public beta deployment is claimed here.

### Documentation & Reports

See [`docs/README.md`](docs/README.md) for the full index of architecture docs, ADRs, deployment guides, testing strategies, and engineering reports.

---

## Screenshots & Product Experience

No static product screenshots are currently committed in the repository. When screenshots are captured from a clean seeded workspace (free of secrets or personal data), add them under `docs/assets/` and link them here:

| View | Preview |
| :--- | :--- |
| Login & Theme Toggle | *Screenshot pending (`docs/assets/`)* |
| Project Workspace & Overview | *Screenshot pending (`docs/assets/`)* |
| AI Assistant (General & Project Intelligence) | *Screenshot pending (`docs/assets/`)* |
| GitHub Contribution Timeline & Code Map | *Screenshot pending (`docs/assets/`)* |
| Project Intelligence, Risks & Alerts | *Screenshot pending (`docs/assets/`)* |
| Handover & Member Onboarding | *Screenshot pending (`docs/assets/`)* |

---

## Contributing & License

### Contributing

1. Fork or branch from `master`.
2. Keep changes focused and ensure both backend (`pytest`) and frontend (`npm test`, `npx tsc --noEmit`, `npm run build`) checks pass.
3. Never commit `.env` files, credentials, local databases, or generated artifacts.
4. Report bugs or propose improvements via [GitHub Issues](https://github.com/sarishanasane-beep/INHERIT/issues).

### License

No `LICENSE` file is currently present in this repository. All rights remain reserved by the repository owner until an explicit license is added.

---

<div align="center">

**INHERIT** — Preserve project memory. Reduce knowledge loss. Onboard with evidence.

</div>
