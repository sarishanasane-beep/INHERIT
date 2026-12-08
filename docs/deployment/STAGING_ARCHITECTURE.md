# INHERIT — Controlled Staging Architecture Design

> [!IMPORTANT]
> This architecture is a **minimal single-region staging blueprint** designed to close external release gates G1–G5 without introducing Kubernetes, microservices, or unnecessary operational complexity. **No cloud resources have been provisioned or purchased.** Pricing estimates must be confirmed against current provider billing pages before provisioning.

---

## 1. Architecture Diagram

```mermaid
flowchart TB
    User["Pilot User Browser (HTTPS)"] -->|"TLS 1.2+ / SPA Assets"| WebHost["Static Frontend Hosting (Vite SPA)"]
    User -->|"OIDC PKCE Login / JWKS"| OIDC["Managed OIDC Identity Provider (Clerk / Auth0 / Supabase Auth)"]
    User -->|"REST API + Bearer JWT (HTTPS)"| API["FastAPI Backend Service (create_app)"]

    API -->|"Fetch Public Keys (JWKS)"| OIDC
    API -->|"Transaction-Local RLS GUCs + SQL (psycopg + SSL)"| PG["Managed PostgreSQL 16 (NOSUPERUSER NOBYPASSRLS Role)"]
    API -->|"Encrypted Put/Get/Delete + Signed Adapter"| Bucket["Private Object Storage Bucket (S3 / R2, KMS AES-256)"]
    API -->|"Pre-Storage Scan"| AV["Malware Scanner (ClamAV Sidecar / Managed Scan)"]
    API -->|"Optional: Public GitHub Only (SSRF Guarded)"| GitHub["api.github.com (Public Repos Only)"]
    API -->|"Gated by Contract & Quota"| AI["Verified External AI Provider"]

    Worker["Background Worker Process (worker/runner.py)"] -->|"tenant_transaction RLS + Job Queue"| PG
    Worker -->|"Verified Extraction Inference"| AI
    PG -.->|"WAL PITR + pg_dump Snapshots"| Backups["Isolated Backup Storage + Versioning"]
    Bucket -.->|"Object Versioning Replication"| Backups
```

---

## 2. Minimal Staging Components & Responsibilities

| Component | Recommended Minimal Topology | Low-Cost Staging Candidates (Verify Current Pricing) | Responsibility |
| --- | --- | --- | --- |
| **Frontend Hosting** | Single static CDN deployment (`frontend/dist`) | Cloudflare Pages / Vercel / Netlify static tier *(confirm current pricing)* | Serves built React + Vite SPA over HTTPS with CSP and SPA fallback routing |
| **Backend API Hosting** | Single container/web service (`uvicorn backend.app.main:create_app --factory`) | Railway / Render / Fly.io single web instance *(confirm current pricing)* | Enforces JWT auth, RBAC, upload validation, SSRF checks, rate limits, and tenant-scoped API routes |
| **Background Worker** | Single co-located worker service (`worker/runner.py`) | Dedicated worker process on same platform as API *(confirm current pricing)* | Executes async `background_jobs` under `tenant_transaction`, bounded retries, and active member checks |
| **Managed PostgreSQL 16** | Single managed PG 16 instance (`sslmode=require`) + PITR | Neon / Supabase / RDS / Render PostgreSQL 16 *(confirm current pricing)* | Stores multi-tenant state with Alembic schema (`0001`–`0004`), composite FKs, and `FORCE ROW LEVEL SECURITY` |
| **Managed OIDC Identity** | Hosted OIDC/JWKS tenant | Auth0 / Clerk / Supabase Auth free/dev tier *(confirm current pricing)* | Authenticates users via standard OIDC, signs RS256/ES256 JWTs, rotates keys via JWKS |
| **Private Object Storage** | Single private versioned bucket + KMS encryption | Cloudflare R2 / AWS S3 private bucket *(confirm current pricing)* | Stores uploaded document binaries keyed by `<organization_id>/<uuid><ext>` |
| **Malware Scanner** | Single private ClamAV container or bucket scan hook | Self-hosted `clamd` container in private network *(confirm compute cost)* | Scans uploaded payloads before writing to object storage / marking processed |
| **Logs & Monitoring** | Platform JSON stdout aggregation + health/readiness probes | Managed platform log drain + `/health` & `/ready` checks *(confirm pricing)* | Tracks `request_id`, HTTP `429`/`5xx`, DB readiness, and worker job failures without PII/secrets |

*Non-goals for staging:* No Kubernetes, no service mesh, no multi-region active-active database, no unverified external billing services.

---

## 3. Data Flows, Trust & Tenant Isolation Boundaries

1. **Public Internet -> Frontend & API Edge:**
   - TLS terminates at platform edge; CORS (`INHERIT_CORS_ORIGINS`) restricts browser origins strictly to the staging SPA origin (no wildcard `*`).
   - Browser never holds AI API keys, database URLs, or storage bucket credentials.
2. **Authentication Boundary (`OIDCJwksAuthProvider`):**
   - Backend accepts only OIDC RS256/ES256 tokens verified against `AUTH_JWKS_URL`, exact `AUTH_ISSUER`, and exact `AUTH_AUDIENCE` with `exp`/`nbf`/`sub`/`email` validation.
   - `/api/v1/auth/dev-login` returns HTTP `403` when `INHERIT_ENV` is `staging` or `production`.
3. **Database Tenant Boundary (Defense in Depth):**
   - Application layer enforces `require_org_member` / `require_project_in_org` / `require_project_member` and sets transaction-local GUCs (`app.current_organization_id` and `app.current_user_id` via `set_config(..., true)`).
   - PostgreSQL enforces `FORCE ROW LEVEL SECURITY` on all `30` tenant tables under a **`NOSUPERUSER NOBYPASSRLS`** runtime DB role (`migrations` run with a separate owner/admin role only during deploy).
4. **Object Storage Boundary:**
   - API never exposes raw filesystem or S3 paths; downloads pass RBAC + DB ownership checks and stream bytes or authorized short-lived downloads.
5. **Outbound Integration & AI Boundaries:**
   - GitHub sync validates HTTPS `github.com/<owner>/<repo>`, rejects private/loopback DNS targets, and disables redirects (`follow_redirects=False`).
   - AI requests keep provider secrets server-side, apply per-org daily token quotas (`ai_daily_token_limit`), and record AI usage metadata per tenant.

---

## 4. Secret Management & Failure Modes

- **Secret Storage:** Inject all secrets (`DATABASE_URL`, bucket access keys, AI provider keys) exclusively via platform secret manager env vars — never via committed `.env` files or frontend `VITE_*` variables.
- **Fail-Closed Startup Guards:** `create_app` refuses to boot in `staging`/`production` if `AUTH_PROVIDER_MODE=dev_jwt`, OIDC issuer/audience/JWKS are blank, `STORAGE_BACKEND=local`, `DATABASE_URL` uses `sqlite`, or `AI_PROVIDER_MODE=mock` (unless staging explicitly sets `ALLOW_STAGING_MOCK_AI=true` for non-AI infra validation).
- **Primary Failure Modes:**
  - *IdP/JWKS outage:* `/ready` remains operational for DB diagnostics while protected API requests fail closed (`401`).
  - *Single-instance rate limiter:* Current sliding-window rate limiter in `backend/app/main.py` (`120 req/min` in staging/prod) is process-local; scaling beyond 1 backend instance requires Redis-backed rate limiting.
  - *Worker or AI outage:* Document uploads remain safely persisted; AI extraction jobs retry boundedly and fail cleanly without corrupting deterministic project records.
