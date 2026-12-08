# INHERIT

**INHERIT** is an AI-powered project knowledge continuity and team handover SaaS platform.

> **Primary philosophy:** *Team members may change, but the project's accumulated knowledge should never be lost.*

## The Problem It Solves

Project knowledge is routinely fragmented across code repositories, chat threads, documents, task trackers, and individual team members' memories. When a team member leaves, rotates, or becomes unavailable, teams lose critical context: why technical decisions were made, which work is incomplete or blocked, what assumptions the system depends on, and what an incoming developer should do next.

INHERIT builds a persistent, permission-filtered, evidence-backed knowledge layer around each project so that important claims trace back to verified sources, AI interpretations are clearly distinguished from verified facts, and handovers are versioned and human-approved.

## Current Stage: Phase 0 — AI Feasibility Spike

This repository is currently in **Phase 0 (AI Feasibility Spike)**, establishing repository hygiene, structured Pydantic knowledge schemas, deterministic source-span validation, and a seeded test dataset before building Phase 1 infrastructure or live provider integrations.

## Planned Initial Technology Stack

Per the Master Specification v3.0:
- **Frontend (planned Phase 1+):** React, TypeScript, Vite, Tailwind CSS
- **Backend (planned Phase 1+):** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy, Alembic
- **Database & Coordination (planned Phase 1+):** PostgreSQL (with Row-Level Security), Redis, Object Storage
- **AI Provider (target, subject to technical verification):** BharatCode API behind an `AIProvider` abstraction
- **Phase 0 Spike Stack (active now):** Python 3.12.10, Pydantic v2, HTTPX, python-dotenv, Pytest

## Development Roadmap Overview

- **Phase 0 — AI Feasibility Spike (current):** Provider interface, structured schemas, deterministic span validation, seeded dataset, and benchmark baseline.
- **Phase 1 — Engineering Foundation:** Architecture finalization, database conventions, multi-tenant isolation & RLS, CI, staging, logging, backups.
- **Phase 2 — Identity and Project Access:** Auth integration, organizations, projects, memberships, RBAC, audit logs.
- **Phase 3 — Core Project Workspace:** Tasks, history, conversations, documents, activity, initial Code Map, open questions.
- **Phase 4 — Knowledge Ingestion and Extraction:** Source registry, extraction, span validation, derived-claim lifecycle, keyword search.
- **Phase 5 — Project AI Assistant:** Permission-filtered retrieval, citations, abstention, private assistant history, usage accounting.
- **Phase 6 — GitHub Public Repository Integration:** SSRF-safe public repo ingestion, metadata, identity mapping.
- **Phase 7 — Handover Engine:** Member knowledge cards, task dispositions, versioned handovers, dual/unavailable-member approvals.
- **Phase 8 — Incoming Member Onboarding & MVP:** Scoped grants, starter plans, acknowledgements, cold-start imports, private beta readiness.
- **Phases 9–11:** Advanced intelligence, proactive knowledge-gap prevention, and public SaaS release.

## Master Specification Location

The governing specification (**INHERIT Master Product, Architecture & Engineering Specification v3.0**) is stored at:
- [docs/product/INHERIT.docx](docs/product/INHERIT.docx)

## Local Setup (Phase 0)

1. Ensure **Python 3.12.10** is installed.
2. Create and activate the project-local virtual environment:
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install the Phase 0 dependencies inside `.venv`:
   ```powershell
   python -m pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` when configuring local credentials (never commit `.env`):
   ```powershell
   Copy-Item .env.example .env
   ```
5. Run automated tests:
   ```powershell
   pytest
   ```
6. Run the Phase 0 deterministic validation spike script:
   ```powershell
   python scripts/phase0_spike.py
   ```
