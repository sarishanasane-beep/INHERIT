# INHERIT — Staging Hosting & Infrastructure Provider Comparison

> [!IMPORTANT]
> No cloud accounts, resources, domains, or subscriptions have been provisioned or purchased. Pricing tiers vary by region and date — **confirm current provider pricing and free-tier/trial terms directly on vendor pages before provisioning**.
>
> **Updated 2026-12-10 (Prompt 12.2 Consolidation):** Historical comparisons below are preserved. Refer to [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md) and [FINAL_STAGING_ARCHITECTURE_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_ARCHITECTURE_PROMPT_12_2.md) as the authoritative Prompt 12.2 baseline.
>
> **Updated 2026-12-09 (Prompt 12 Budget & ClamAV RAM Research):** See [PROVIDER_COMPARISON_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/PROVIDER_COMPARISON_PROMPT_12.md), [STAGING_COST_MODEL_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_COST_MODEL_PROMPT_12.md), and [STAGING_ARCHITECTURE_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_ARCHITECTURE_PROMPT_12.md) for current ₹0–₹1,000/month INR cost modeling and updated compute/database tradeoffs.
>
> - **Previously Considered Options (Pre-Budget Audit):** Railway, Render, Fly.io, AWS ECS, Cloud Run (still valid technically when budget rises above `₹2,200–₹6,000/mo`, e.g., Option C reliability fallback).
> - **Newly Researched Options & Crucial Finding:** Official ClamAV documentation requires `3–4 GiB` RAM default (`1.5–2 GiB` absolute minimum with `ConcurrentDatabaseReload=no`), causing Render Starter (`512 MB` = `$7/mo`) to OOM and Render Standard (`2 GB` = `$25/mo`) / Railway 24/7 `2 GB` (`~$20/mo`) to exceed `₹1,000/month`. Furthermore, `worker/runner.py`'s `2s` polling exhausts Neon Free's `100 CU-hours/mo` cap unless polling cadence is increased.
> - **Current Recommendation (Under ₹1,000/mo):** **Hetzner Cloud `CX23` (`4 GB` RAM EU @ `€5.99/mo` ≈ `₹727/mo` w/ 18% IGST & forex) running FastAPI + Worker + private ClamAV**, paired with free tiers of **Supabase (`ap-south-1` Mumbai, + nightly `pg_dump` to R2)**, **Cloudflare R2**, **Cloudflare Pages**, and **Auth0 OIDC** (or **Oracle Always Free `12 GB` ARM** at `₹0` if capacity is obtainable).
> - **Unverified Assumptions:** Live EU-to-Mumbai `CX23` latency, Hetzner India KYC processing turnaround, and BharatCode multi-tenant SaaS legal authorization (Gate G6).

---

## 1. Selection Criteria for INHERIT Private Staging

INHERIT runs as a clean modular monolith with:
- A containerized FastAPI API (`Dockerfile.backend`)
- A dedicated containerized Python background worker (`python -m worker.runner` using the same image)
- A static React + Vite SPA (`frontend/Dockerfile` or static CDN hosting)
- Managed PostgreSQL 16 supporting `NOSUPERUSER NOBYPASSRLS` roles, `FORCE ROW LEVEL SECURITY`, TLS (`sslmode=require`), and automated backups/PITR
- Private S3-compatible object storage with encryption at rest and presigned URLs
- A private ClamAV sidecar/service on internal networking (no public exposure)
- Standards-compliant OIDC + JWKS identity provider supporting Authorization Code + PKCE

---

## 2. Backend & Worker Runtime Candidates

| Option | Operational Complexity | Security & Private Networking | Suitability for Solo Developer | Cost Note |
| --- | --- | --- | --- | --- |
| **Render** (Web Service + Background Worker) | Low (GitHub/Docker deploys, managed health checks) | Private internal networking for worker/Postgres/ClamAV on paid plans; managed TLS | Strong — minimal ops overhead for API + worker pair | *Verify current provider pricing* |
| **Railway** | Very low (Procfile/Dockerfile multi-service) | Private internal DNS (`*.railway.internal`) cleanly supports FastAPI -> ClamAV TCP `:3310` & Postgres | Strong — fast staging bring-up for multi-container monolith + worker + ClamAV | *Verify current provider pricing* |
| **Fly.io** | Medium (Fly Machines, `fly.toml`, 6PN private network) | Strong WireGuard private mesh for ClamAV sidecar and Postgres; fine-grained machine sizing | Good if comfortable with CLI & regional machine config | *Verify current provider pricing* |
| **AWS (ECS Fargate + RDS + S3)** | High (VPC, IAM, ALB, ECS task defs, NAT/endpoints) | Enterprise-grade VPC isolation, KMS, IAM roles without static keys | Over-engineered for initial private beta staging; migrate later when scale justifies | *Verify current provider pricing* |
| **Google Cloud Run** | Low–Medium | Requires VPC connector/sidecar or Cloud Tasks for worker (`worker.runner` loop is better suited to always-on container or job polling) | Less natural fit for `clamd` persistent daemon + polling worker | *Verify current provider pricing* |

**Previously Considered Minimal PaaS Runtime (Pre-Prompt 12, >₹1,000/mo):** **Railway** or **Render** (2 Docker services + private ClamAV container; deferred above due to `~₹2,200–₹2,800+/mo` ClamAV RAM cost). **Current Sub-₹1,000/mo Recommendation:** See [PROVIDER_COMPARISON_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/PROVIDER_COMPARISON_PROMPT_12.md) (**Hetzner `CX23` `4 GB`** or **Oracle Always Free ARM `12 GB`**).

---

## 3. Managed PostgreSQL 16 Candidates

| Option | PostgreSQL 16 & Custom Roles (`NOSUPERUSER NOBYPASSRLS`) | Pooling & Transaction-Local RLS (`set_config(..., true)`) | Backups & PITR | Cost Note |
| --- | --- | --- | --- | --- |
| **Neon** | Supports PG 16 and non-superuser roles | Compatible when using direct non-pooled TLS endpoint or session-compatible pooler; verify pooled transaction mode behavior (`startup options` vs `SET LOCAL`) | Branching + PITR snapshots | *Verify current provider pricing* |
| **Supabase Postgres** | Supports PG 16; `postgres` is superuser so create dedicated `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) | Direct connection (port 5432) or Supavisor session mode recommended so connection `options=-c statement_timeout` & session health stay predictable | Daily backups + PITR on paid tier | *Verify current provider pricing* |
| **RDS PostgreSQL 16** | Full control over `inherit_migrator` + `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) + KMS encryption | Direct TLS endpoint + optional RDS Proxy | Automated daily snapshots + WAL PITR | *Verify current provider pricing* |
| **Render Managed PostgreSQL** | Supports PG 16 & custom role creation (verify role creation privileges on chosen plan) | Direct private TLS URL | Daily logical/physical backups | *Verify current provider pricing* |

**Mandatory Verification Step Before Accepting Any Postgres Host:** Run the RLS smoke verification using the exact runtime `inherit_app` connection string confirming `rolsuper = false` and `rolbypassrls = false`.

---

## 4. Private Object Storage Candidates

| Option | S3 API Compatibility | Encryption & Access Control | Cost & Egress Note |
| --- | --- | --- | --- |
| **Cloudflare R2** | S3-compatible endpoint (`S3_ENDPOINT_URL`) + presigned URLs | Private by default, SSE-managed encryption, scoped API tokens | Zero egress fees (*verify current R2 limits & pricing*) |
| **AWS S3** | Native S3 (`S3_ENDPOINT_URL=""`) | Bucket Public Access Block, KMS CMK (`S3_KMS_KEY_ID`), IAM least-privilege policies, Object Versioning | Standard storage + request/egress rates (*verify current pricing*) |

**Recommended Choice:** **Cloudflare R2** or **AWS S3** with `Block Public Access` enabled, versioning active, and short-lived presigned URLs (`<= 300s`).

---

## 5. Managed OIDC Identity Candidates

| Option | Standard OIDC Discovery + JWKS + PKCE | Notes |
| --- | --- | --- |
| **Auth0** | Native OIDC `/.well-known/openid-configuration`, RS256 JWKS, strict `aud`/`iss` + `email_verified`, PKCE SPA support | Easiest standards fit with INHERIT's `OIDCJwksAuthProvider` and SPA PKCE client |
| **Clerk** | OIDC / JWT templates with custom JWKS; verify `iss`/`aud`/`email_verified` claims match backend checks | Strong UX, slightly more claim-template setup |
| **Supabase Auth** | Built-in OIDC/JWT when paired with Supabase; verify RS256/ES256 asymmetric JWKS (avoid HS256 shared secrets in production) | Convenient if co-located with Supabase DB |

---

## 6. Redis Evaluation (Phase H Justification)

**Decision: Do NOT provision Redis for initial single-replica staging.**

Verified against the current codebase:
1. **Background Jobs ([runner.py](file:///D:/Projects/INHERIT/worker/runner.py)):** Asynchronous work (`background_jobs`) is already persisted in PostgreSQL with tenant isolation (`FORCE ROW LEVEL SECURITY`), idempotency keys, retry caps, cancellation, and execution-time project-membership re-checks. The new tenant-safe `run_worker_loop` polls per-organization within `tenant_transaction` without bypassing RLS.
2. **Rate Limiting ([main.py](file:///D:/Projects/INHERIT/backend/app/main.py)):** Current sliding-window rate limiting uses process-local `rate_buckets`, which is accurate for a **single staging backend container**.
3. **When Redis Becomes Necessary:** Only when scaling `backend` or `worker` horizontally (`>= 2` instances) so rate-limit counters stay consistent across replicas and worker queue wakeups avoid redundant DB polling. Redis must never hold authoritative tenant records or replace PostgreSQL RLS.
