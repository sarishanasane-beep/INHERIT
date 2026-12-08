# INHERIT — Known Issues and External Blockers

1. **PostgreSQL & Redis not installed locally on host (`psql`, `redis-server`, `docker` unavailable on `PATH`):**
   - **Impact:** Alembic migrations and PostgreSQL RLS policies can be authored, syntax-checked, and tested against SQLite for ORM/service logic, but live PostgreSQL RLS enforcement tests require a PostgreSQL 15+ instance (local install, Docker, or hosted dev DB).
   - **Status:** Open external environment dependency.
2. **BharatCode live API verification & commercial terms:**
   - **Impact:** Live BharatCode inference cannot be executed or exposed to multi-tenant users until official API endpoints, structured-output support, and commercial multi-tenant licensing are verified.
   - **Mitigation:** `AIProvider` abstraction + `MockAIProvider` for deterministic tests + dev-only adapter boundary.
3. **Managed Authentication Provider (Clerk / Auth0 / Supabase Auth) not provisioned:**
   - **Impact:** Production OIDC/JWKS sign-in requires provisioning an external tenant; backend uses `AuthProvider` adapter with a strict dev/test-only signed token provider in the meantime.
4. **Original OneDrive folder (`C:\Users\Priya\OneDrive\Documents\HACKATHON\INHERIT--\INHERIT`) preserved untouched:**
   - **Note:** Active development continues in `D:\Projects\INHERIT`; original folder was intentionally left untouched per safety rules.
