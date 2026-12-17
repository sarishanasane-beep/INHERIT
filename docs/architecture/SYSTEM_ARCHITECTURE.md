# INHERIT — System Architecture

**Status:** Baseline Architecture (Phase 2)  
**Governing Specification:** `docs/product/INHERIT.docx` (v3.0)

## 1. Architectural Style: Modular Monolith + Separate Worker

INHERIT uses a **modular monolith** backend with a **separate background worker process** sharing the same domain/repository modules, avoiding premature microservices complexity for a solo-operated SaaS MVP.

```text
Users (Browser)
   |
   v
React + TypeScript + Vite + Tailwind CSS (Frontend SPA)
   |  HTTPS / JSON (/api/v1)
   v
FastAPI Backend (Modular Monolith)
   ├── core/        (config, structured logging, request IDs, errors, rate limits)
   ├── security/    (AuthProvider adapter, JWT verification, RBAC, upload guards)
   ├── db/          (SQLAlchemy 2 session management, transaction-local RLS context)
   ├── models/      (Multi-tenant ORM entities with organization_id & project_id)
   ├── repositories/(Tenant-scoped data access)
   ├── services/    (Business logic: orgs, projects, tasks, docs, knowledge, handover)
   ├── api/v1/      (Versioned REST routers + Pydantic request/response schemas)
   ├── ai/          (AIProvider abstraction, prompts, span_validator, extraction, retrieval, assistant/ orchestration, evaluation)
   ├── ingestion/   (Deterministic parsers for PDF/DOCX/TXT/MD/CSV + bounded offset chunking)
   └── integrations/(Object storage abstraction, SSRF-safe public GitHub Contribution Intelligence sync & static Code Map analyzer)
   |
   +---> PostgreSQL (Primary DB + Full-Text Search + RLS policies)
   +---> Object Storage (Local safe dev store / S3-compatible interface)
   +---> Background Worker (`worker/` sharing `backend/app` domain & tenant context)
```

## 2. Core Architectural Invariants

1. **Project as Central Knowledge Entity:** Tasks, discussions, documents, decisions, open questions, Code Map entries, and handovers all attach to a project inside an organization tenant.
2. **Backend-Enforced Multi-Tenancy:** Every request authenticates the user, verifies organization and project membership in backend dependencies, and sets transaction-local tenant context (`SET LOCAL app.current_organization_id`) for PostgreSQL RLS defense-in-depth.
3. **Two-Pass Knowledge Integrity:** AI extraction produces candidate records validated deterministically by `span_validator.py`; AI interpretations are never promoted to verified direct facts automatically.
4. **Immutable Handover Versioning:** Approvals bind to a specific `HandoverVersion` snapshot; subsequent edits create a new version without transferring old approvals. Handover initiation, 14-section evidence assembly (`handover_intelligence.py`), explicit human-confirmed task ownership transfer, role-personalized Day 1 / Week 1 onboarding plans, and handover-scoped Q&A ("Ask the Previous Owner") operate exclusively on permitted, non-private project sources with expiring/revocable grant boundaries.
5. **Private-by-Default Assistant Conversations:** Member-to-AI assistant conversations remain scoped to the requesting user unless explicitly shared into project knowledge and are excluded from member cards, handover snapshots, and incoming-member Q&A.
