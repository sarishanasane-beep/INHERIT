# INHERIT — Testing Strategy

1. **Deterministic AI & Knowledge Validation Tests (`backend/tests/`):** Span matching, multi-source mismatches, minimum span bounds, derived-claim provenance, contradiction preservation, prompt-injection resistance, abstention, handover validation.
2. **Multi-Tenant & Authorization Tests (`backend/tests/`):** Cross-organization isolation, cross-project isolation, private AI conversation isolation (even from org owners), incoming-member scoped handover access, unavailable-departing-member approvals.
3. **API & Workflow Tests (`backend/tests/`):** FastAPI `TestClient` / `httpx` end-to-end journeys covering org/project creation, tasks, decisions, open questions, documents, knowledge extraction, assistant queries, Code Map, member cards, handovers, notifications, and audit logs.
4. **PostgreSQL RLS Tests:** Explicit SQL migration & RLS policy verification tests (guarded cleanly to execute when `TEST_POSTGRES_URL` is configured, never silently claiming PG RLS passed on SQLite).
5. **Frontend Tests (`frontend/`):** Vitest + React Testing Library component/form/state tests + TypeScript typecheck + production Vite build verification.
