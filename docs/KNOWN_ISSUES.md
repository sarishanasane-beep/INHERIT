# INHERIT — Known Issues and External Blockers

1. **PostgreSQL / Docker / Redis unavailable on current Windows host (`psql`, `docker` missing on `PATH`):**
   - Live PostgreSQL RLS verification (`test_live_postgresql_rls_non_superuser_isolation`) skips cleanly until `TEST_DATABASE_URL` points to PostgreSQL 15+.
2. **BharatCode official API docs & commercial multi-tenant licensing unverified:**
   - System defaults to `MockAIProvider`; `BharatCodeDevProvider` is strictly gated to local dev experiments.
3. **Managed OIDC provider (Clerk / Auth0 / Supabase) not provisioned:**
   - `OIDCJwksAuthProvider` is implemented and tested against JWT validation invariants, while local dev uses `DevJwtAuthProvider` (strictly disabled in staging/production).
4. **Binary PDF text extraction & production S3/ClamAV/Email:**
   - Binary PDFs are stored safely with `stored_pending_binary_extraction` status rather than fabricated text; S3, ClamAV, and email remain explicit integration boundaries.
5. **In-memory rate limiting:**
   - `backend/app/main.py` uses an in-memory per-IP sliding window sufficient for single-process dev/beta; multi-replica production deployments will require Redis-backed shared rate limiting.
6. **Keyword-based search scale ceiling:**
   - `backend/app/ai/retrieval/keyword_search.py` performs filtered keyword retrieval suitable for local/early pilot projects; large repositories will need PostgreSQL GIN `tsvector` indexing.
