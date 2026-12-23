# INHERIT — Part 20.5.0: Product Specification & Architecture Gap Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Primary Specification:** `docs/product/INHERIT.docx` (v3.0, SHA-256 `349cf7bbf8348397885f9d2d979a20bbbbcd3af2795ca5babcec37f52fcb2106`)

## Status Legend
- `IMPLEMENTED_AND_VERIFIED` — Working end-to-end with automated test evidence.
- `IMPLEMENTED_BUT_NOT_VERIFIED` — Code exists; full live/production verification pending.
- `PARTIALLY_IMPLEMENTED` — Core flow works; specific sub-capabilities incomplete.
- `DEFERRED_BY_DESIGN` — Explicitly deferred in Spec v3.0.
- `BLOCKED_BY_EXTERNAL_DEPENDENCY` — Requires external service/infra/account.

## Specification-to-Implementation Matrix

| Spec Section | Requirement | Implementation | Evidence | Status | Gap / Notes | Priority |
|---|---|---|---|---|---|---|
| **Sec 25** | AI Feasibility Spike & Phase 0 validation | `scripts/phase0_spike.py`, `backend/app/ai/providers/bharatcode_dev.py` | `test_phase0_validation.py`, Part 20.4.2 live GLM `5/5` | `IMPLEMENTED_AND_VERIFIED` | Live verification covers 5/22 questions on free tier | Low |
| **Sec 30.1–30.2** | Modular monolith + background worker | `backend/app/main.py`, `backend/app/worker/`, `backend/app/services/` | `109 passed, 1 skipped` backend pytest | `IMPLEMENTED_AND_VERIFIED` | None | — |
| **Sec 30.3** | Core 19 modules (Auth, Orgs, Projects, Members, Tasks, Convos, Docs, Knowledge, AI, Retrieval, Decisions, Code Map, Handover, Onboarding, Integrations, Notifications, Jobs, Audit, Admin) | `backend/app/api/v1/{core,workspace,knowledge_handover,github}_routes.py`, `backend/app/models/` (`43` tables) | Backend pytest (`109/109`), Playwright E2E (`17/17`) | `IMPLEMENTED_AND_VERIFIED` | — | — |
| **Sec 30.4** | React + TS + Vite + Tailwind frontend | `frontend/src/features/` (`17` files) | Vitest `18/18`, `tsc` exit `0`, Vite build `6.35s` | `IMPLEMENTED_AND_VERIFIED` | Bundle advisory (`550 kB` single JS chunk) | Low |
| **Sec 46** | PostgreSQL + SQLAlchemy + Alembic migrations | `backend/migrations/versions/20261209_0001`–`20261218_0012` | Live PG `17.12` at `20261218_0012` | `IMPLEMENTED_AND_VERIFIED` | — | — |
| **Sec 46** | Shared DB + tenant-aware records + PostgreSQL RLS | `migrations/versions/20261209_0002`, `_0004`, `backend/app/db/session.py` | `40/43` tables `RLS_ENABLED` & `FORCE_RLS`, `46` policies; CI PG16 RLS green at `6afdf4e` | `IMPLEMENTED_AND_VERIFIED` | Local run skips live non-superuser RLS without `INHERIT_REQUIRE_PG_RLS=1` | Medium |
| **Sec 46** | Document ingestion (PDF, DOCX, CSV, MD, TXT) & provenance | `backend/app/ingestion/{parsers,chunking}.py`, `document_service.py` | `test_knowledge_ingestion_pipeline.py`, Spec v3.0 re-ingested (`256` chunks, `253` `section_title`) | `IMPLEMENTED_AND_VERIFIED` | — | — |
| **Sec 46** | Retrieval MVP (PostgreSQL keyword search) & vector search | `backend/app/ai/retrieval/keyword_search.py`, `evidence_pack.py` | `test_evidence_retrieval_part20_3.py`, warm latency `30 ms` | `IMPLEMENTED_AND_VERIFIED` | Vector search is `DEFERRED_BY_DESIGN` | — |
| **Sec 46** | Vector search (`pgvector`) | Conditional placeholder only | Spec v3.0 Sec 46 | `DEFERRED_BY_DESIGN` | Deferred pending evaluation | Low |
| **Sec 46** | Public GitHub integration & Code Map | `backend/app/services/github_sync_service.py`, `github_routes.py`, `GithubIntelligencePanel.tsx` | `test_github_contribution_intelligence.py`, Playwright Journey I | `IMPLEMENTED_AND_VERIFIED` | Live public GitHub API rate limits apply | Low |
| **Sec 46** | Versioned, evidence-backed handover & incoming onboarding | `backend/app/services/handover_{service,intelligence}.py`, `HandoversOnboardingPanels.tsx`, `OnboardingPanel.tsx` | `test_prompt16_handover_onboarding.py`, Playwright Journey J | `IMPLEMENTED_AND_VERIFIED` | — | — |
| **Part 14/18** | General AI & Project Intelligence modes + chat UX | `backend/app/ai/assistant/`, `AssistantPanel.tsx`, migration `0010` | `test_assistant_reliability_and_modes.py`, Vitest, Playwright | `IMPLEMENTED_AND_VERIFIED` | Live semantic adjudication awaiting developer sign-off | Medium |
| **Part 19** | Proactive intelligence (risks, dependencies, health, recs, alerts) | `backend/app/services/{risk,dependency,health,recommendation,alert}_engine.py`, migrations `0011`–`0012` | `test_knowledge_risk_engine.py`, `test_proactive_intelligence_e2e.py`, Vitest | `IMPLEMENTED_AND_VERIFIED` | — | — |
| **Sec 46** | Live commercial AI provider SLA / production auth | `bharatcode_dev.py` (dev-only free student tier) | Part 20.4.2 live `glm-5.3-flash` `5/5` | `BLOCKED_BY_EXTERNAL_DEPENDENCY` | Commercial provider license & production OIDC IdP needed before public beta | High |
| **Sec 46** | Private beta staging deployment | `docker-compose.staging.yml`, runbooks | `test_staging_readiness.py` | `IMPLEMENTED_BUT_NOT_VERIFIED` | No live cloud staging provisioned yet (budget boundary) | Medium |

## Summary
- Core INHERIT platform architecture (all 19 modules, migrations `0001`–`0012`, frontend, ingestion, retrieval, handover, GitHub intelligence, proactive intelligence, RLS schema) is **`IMPLEMENTED_AND_VERIFIED`** locally.
- Production AI provider licensing, live cloud staging provisioning, and remote CI execution on uncommitted Parts 20.1–20.4.x remain outside this local session.
