# ADR-001: Modular Monolith with PostgreSQL RLS

- **Date:** 2026-12-09
- **Status:** Accepted
- **Context:** INHERIT is a solo-developed multi-tenant SaaS platform requiring strong tenant isolation without distributed-system operational overhead.
- **Options Considered:** (1) Microservices per domain; (2) Modular monolith with separate background worker sharing domain modules and PostgreSQL RLS.
- **Selected Decision:** Modular monolith (`backend/app`) with a separate worker (`worker/`) and shared PostgreSQL database protected by backend RBAC plus transaction-local RLS.
- **Consequences:** Faster iteration, single migration history, simpler local setup, and clear module boundaries that can be extracted later if needed.
