# ADR-003: Managed Authentication Adapter Boundary

- **Date:** 2026-12-09
- **Status:** Accepted
- **Context:** Spec Section 32 prohibits hand-rolling production password hashing, email verification, and account recovery, while no managed auth tenant (Clerk/Supabase/Auth0) is provisioned yet for local autonomous execution.
- **Selected Decision:** Define an `AuthProvider` interface (`backend/app/security/auth.py`) supporting standard JWT/JWKS verification for managed providers (Clerk/Auth0/Supabase) plus an explicit dev-only HMAC JWT adapter gated strictly to `INHERIT_ENV=development` / `test`.
- **Consequences:** Full backend RBAC, organization/project membership, and API authorization can be tested deterministically now while plugging in a managed provider via environment config without rewriting routes.
