# INHERIT — Cloud Provider Comparison & Compatibility Audit (Prompt 12)

> [!WARNING]
> **Revised in Prompt 12.1 (2026-12-09) — Historical Prompt 12 Record Preserved Below:**
> 1. **ClamAV on `4 GB` RAM (`CX23`):** Default `ConcurrentDatabaseReload yes` spikes RSS to `~2.4–3.0+ GiB`, making `4 GB` `CONDITIONALLY SAFE WITH STRICT CONCURRENCY LIMITS` only (`ConcurrentDatabaseReload no`, `MaxThreads 2`, `--workers 1`, `2 GB` swapfile, and mandatory target-host reload testing). `CX33` (`8 GB`) is `SAFE WITH HEADROOM`.
> 2. **Hetzner IPv4 Pricing:** Primary IPv4 adds `+€0.50/mo`, bringing `CX23 + IPv4` landed cost to `~₹790/mo` (see [REVISED_STAGING_COST_MODEL_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/REVISED_STAGING_COST_MODEL_PROMPT_12_1.md)).
> 3. **Supabase IPv4 Routing:** Free direct `5432` is IPv6-only (`$4/mo` IPv4 add-on); use **Supavisor Session Mode (`aws-0-ap-south-1.pooler.supabase.com:5432`)** with `<role>.<project_ref>`.
> 4. **Cloudflare R2 Versioning Correction:** R2 does **not** support native S3 Bucket Versioning; use an append-only secondary backup bucket (`rclone copy`) or Backblaze B2/AWS S3 (see [POSTGRESQL_AND_OBJECT_STORAGE_VERIFICATION_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/POSTGRESQL_AND_OBJECT_STORAGE_VERIFICATION_PROMPT_12_1.md)).

**Research Date:** 2026-12-09  
**Target Budget:** ₹0–₹1,000 INR/month (including India GST/forex awareness)  
**Scope:** Research and planning only — no accounts created, no resources provisioned.

---

## 1. Non-Negotiable Architecture & Security Constraints

Evaluated directly against the verified codebase (`7eef914`):
1. **Frontend:** React + TypeScript + Vite SPA serving `/auth/callback` fallback and security headers ([frontend/nginx.conf](file:///D:/Projects/INHERIT/frontend/nginx.conf)).
2. **Backend + Separate Worker:** Containerized FastAPI API + dedicated polling worker ([worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py)) executing tenant-scoped `background_jobs`.
3. **Database:** Managed PostgreSQL 16 supporting custom `NOSUPERUSER NOBYPASSRLS` runtime role, separate `inherit_migrator` role, `FORCE ROW LEVEL SECURITY` on all 30 tenant tables, `set_config(..., true)` transaction-local GUCs, and startup `-c statement_timeout=...` ([session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py)).
4. **Object Storage:** Private S3-compatible bucket (`S3ObjectStorage` in [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py)), SSE (`AES256`/`aws:kms`), zero public ACLs, `<= 300s` presigned URLs.
5. **Malware Scanning (`clamd`):** Private ClamAV `INSTREAM` scanner (`1.5–4 GiB` RAM footprint per ClamAV official docs!).
6. **OIDC:** Standards-compliant Authorization Code + PKCE (`S256`), JWKS RS256/ES256, `iss`/`aud`/`nonce`/`email_verified` checks; authorization stays inside INHERIT RBAC.

---

## 2. Category-by-Category Provider Evaluation

### 2.1 Backend, Worker & ClamAV Compute Hosting

| Provider | Tier & Price (Research Date: 2026-12-09) | RAM / CPU | Persistent Worker? | ClamAV `1.5–4 GB` Fit? | Sleep / Billing / Card Rules | India / Asia Region |
| --- | --- | --- | --- | --- | --- | --- |
| **Hetzner Cloud CX23** | **€5.99/mo** (~$6.48 USD) EU (`fsn1`/`nbg1`/`hel1`) | 2 vCPU, **4 GB RAM**, 40 GB NVMe | Yes (Docker Compose / systemd) | **Yes** (`ConcurrentDatabaseReload no` or 4 GB headroom fits cleanly) | Hourly w/ monthly cap; no sleep; strict India KYC + non-free email advised; card required | EU default (`~130–170ms` RTT to India); Singapore CPX tiers higher (`€11.49+` for 2 GB) |
| **Oracle Cloud Always Free** | **$0/mo** (Always Free pool) | **2 Ampere A1 OCPUs, 12 GB RAM**, 200 GB Block, 10 TB egress | Yes | **Yes** (`12 GB` RAM runs full stack effortlessly) | No sleep once provisioned; credit card KYC required; severe *"Out of host capacity"* errors on free tier in Mumbai/Singapore | **Mumbai / Hyderabad / Singapore** |
| **Google Cloud Run** | Always Free: 180k vCPU-s, 360k GiB-s, 2M req (Request-based) / 240k vCPU-s (Instance-based); Tier 1: `$0.000024/vCPU-s` (`$0.000018` always-on) | Up to 32 GiB on demand | Only via paid min-instances / Cloud Run Jobs (`24/7` `1 vCPU` = ~720h vs `66.6h` free!) | **Poor for 24/7 ClamAV** (15–30s DB load triggers cold-start > 10s timeouts; always-on exceeds free tier) | Scale-to-zero supported for stateless API only; card required (`asia-south1` eligible for Tier 1 free allowance) | **Mumbai (`asia-south1`)** |
| **Railway** | Free ($1 credit/mo, sleeps ~5–10 min); **Hobby $5/mo** ($5 credit) + `$10/GB-mo` RAM, `$20/vCPU-mo`, `$0.05/GB` egress | Usage-metered | Yes (Hobby does not sleep) | **Too expensive for 24/7 ClamAV** (`2 GB` RAM 24/7 = `$20/mo` RAM + CPU > budget) | Free sleeps & limited to 3 services; card required for Hobby | **Singapore** |
| **Render** | Web Free (`512 MB`, sleeps 15 min idle); Starter `$7/mo` (`512 MB`); Standard **`$25/mo`** (`2 GB`) | Fixed tiers | **No Free tier for Workers** (`$7/mo` Starter min) | **Cannot run ClamAV on 512 MB** (needs `$25/mo` Standard = ~₹2,745+ w/ GST) | Web free sleeps; card required for worker plans | **Singapore** |
| **DigitalOcean / AWS Lightsail** | **4 GB Droplet / Lightsail: $24/mo** (~₹2,630+ w/ GST) | 2 vCPU, 4 GB RAM, 80 GB SSD | Yes | Yes | Predictable flat monthly billing; 18% GST applies in India | **Bangalore (DO)** / **Mumbai (Lightsail)** |

**Sources:** Render (`render.com/pricing`, researched 2026-12-09), Railway (`railway.com/pricing`, researched 2026-12-09), Fly.io (`fly.io/docs/about/pricing/`, researched 2026-12-09 — `shared-cpu-2x 2GB` ~$13.39/mo + `$0.12/GB` India egress), Google Cloud Run (`cloud.google.com/run/pricing`, researched 2026-12-09), Hetzner (`hetzner.com/cloud`, researched 2026-12-09), DigitalOcean & Lightsail (`aws.amazon.com/lightsail/pricing/`, researched 2026-12-09), ClamAV RAM docs (`docs.clamav.net`, researched 2026-12-09).

---

### 2.2 Managed PostgreSQL 16

| Provider | Free Tier & Expiry | Storage & Compute Limits | PG 16 + RLS + `NOBYPASSRLS` | Pooling (`set_config` & `options`) Risk | Backup & Region |
| --- | --- | --- | --- | --- | --- |
| **Supabase Free** | **$0/mo** (no expiry, no card; **pauses after 7 consecutive days of ZERO activity**) | **500 MB DB**, unlimited active compute hours | PG 16/17; custom `inherit_migrator` + `inherit_app` supported | Supavisor Session mode (`port 5432`) safe; Transaction mode (`6543`) requires `is_local=true` & may reject startup `options` — **use direct / session mode cleanly** | Free tier omits automated daily backups (**add encrypted `pg_dump` to R2 cron!**); **Mumbai (`ap-south-1`) available** |
| **Neon Free** | **$0/mo** (never pauses permanently; scales to zero after 5 min idle) | **1 GB storage**, **100 CU-hours/mo** | PG 16/17; RLS + roles supported; provides both PgBouncer & **direct `port 5432`** | **Critical Worker Caution:** `worker/runner.py` polling every `2s` keeps Neon awake 24/7 (`0.25 CU * 720h = 180 CU-hrs > 100 CU-hr cap`!). Also PgBouncer transaction mode incompatible with prepared statements/startup options unless using direct endpoint | Copy-on-write branching; **Singapore (`aws-ap-southeast-1`) closest — NO Mumbai** |
| **Aiven Free** | **$0/mo** (Forever free, no card) | **1 GB disk, 1 GB RAM, 1 CPU** | PG 16 supported; standard PostgreSQL RLS | **No built-in PgBouncer** on Free tier (`max_connections = 20`); AWS Mumbai unavailable on Free (limited DO nodes, e.g., Bangalore DO node when offered) | Limited free backups |
| **Render Postgres** | Free expires in **30 days** (+14d grace -> deleted); Paid `$6–$7/mo` (`256 MB` / `1 GB`) | 1 GB disk | Standard PG 16 + RLS | Direct TLS supported | Free expires in 30 days (**unusable for persistent staging at ₹0**) |

**Sources:** Neon (`neon.com/pricing`, `neon.com/docs/connect/connection-pooling`), Supabase (`supabase.com/pricing`, `supabase.com/docs/guides/platform/regions`), Aiven (`aiven.io/pricing`), Render (`render.com/docs/free`), researched 2026-12-09.

---

### 2.3 Private Object Storage

| Provider | Free Tier | Beyond Free Tier | Egress | S3 API / Presigned / SSE | Card Required? |
| --- | --- | --- | --- | --- | --- |
| **Cloudflare R2** | **10 GB-mo**, **1M Class A**, **10M Class B** | `$0.0185/GB-mo` Standard (`$4.50/M` Class A, `$0.36/M` Class B) | **$0 (Zero egress)** | Compatible w/ `S3ObjectStorage` (`S3_ENDPOINT_URL`, presigned URLs, AES256 managed encryption; note custom AWS KMS CMK `SSEKMSKeyId` not used on R2 -> leave `S3_KMS_KEY_ID=""`) | **Yes (credit card required)** |
| **Backblaze B2** | **10 GB storage**, Class A/B/C API calls free | `$6.95/TB-mo` (~`$0.00695/GB`) | Free up to **3x stored data**, then `$0.01/GB` | S3-compatible endpoint (`S3_ENDPOINT_URL`) + presigned URLs supported; check SSE-S3 header behavior | Verification/card may be prompted at scale |
| **AWS S3 (`ap-south-1` Mumbai)** | **5 GB** (12 months new account only), 20k GET, 2k PUT | `$0.025/GB-mo`, `$0.005/1k` PUT, `$0.0004/1k` GET | First 100 GB free across AWS, then `~$0.1093/GB` | **100% native reference backend** (`SSE-S3`, `aws:kms` CMK, versioning, lifecycle) | **Yes (credit card required + 18% GST)** |

**Sources:** Cloudflare (`developers.cloudflare.com/r2/pricing/`), Backblaze (`backblaze.com/cloud-storage/pricing`), AWS S3 Mumbai (`aws.amazon.com/s3/pricing/`), researched 2026-12-09.

---

### 2.4 OIDC Authentication & Frontend Hosting

- **OIDC Free Tiers (Research Date: 2026-12-09):**
  - **Clerk Free (`₹0`, no card initially):** `50,000` Monthly Retained Users (MRU), `100` orgs; verify OIDC custom app JWKS endpoint (`iss`/`aud`/`email_verified`) vs native Clerk OAuth client setup (`Pro $20–$25/mo` adds enterprise SAML/OIDC IdP bridging).
  - **Auth0 Free (`₹0`, no card unless enabling 1 custom domain):** `25,000` MAU, standard OIDC `/.well-known/openid-configuration`, RS256 JWKS, strict `aud`/`iss`, PKCE SPA native support, email verification (`email_verified`), 1 tenant, Management API limited to `2 req/s`. **(Easiest zero-friction fit with INHERIT's `OIDCJwksAuthProvider` + PKCE `oidc.ts`!)**
  - **Supabase Auth Free (`₹0`, no card):** `50,000` MAU bundled in Mumbai; note default Supabase JWTs often sign with HS256 unless asymmetric JWKS signing keys are configured — **prefer Auth0 OIDC RS256 JWKS so backend never shares an HMAC JWT secret with an external platform**.
- **Frontend Static Hosting (Research Date: 2026-12-09):**
  - **Cloudflare Pages Free (`₹0`):** Commercial use **explicitly allowed**, **unlimited static bandwidth**, `500` builds/month, automatic HTTPS + SPA fallback (`_redirects` or Vite static CDN).
  - **Vercel Hobby (`₹0`):** **Strictly non-commercial** per Terms of Service (`100 GB` fair-use bandwidth); risky even for pre-commercial SaaS staging once transitioning toward pilot users.
  - **Netlify Free (`₹0`):** Commercial allowed, but bounded by `300` monthly credit pool (~`15 GB` max traffic equivalent, pausing site if exhausted).

---

## 3. Compatibility Audit Matrix (Requirements -> Official Support)

| Requirement | **Hetzner CX23 (Backend/Worker/ClamAV)** | **Oracle Free ARM** | **Supabase PG 16 Free (`ap-south-1`)** | **Neon PG 16 Free (`ap-southeast-1`)** | **Cloudflare R2** | **Cloudflare Pages** | **Auth0 Free OIDC** |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **PostgreSQL 16** | N/A (app host) | N/A | Supported by official docs | Supported by official docs | N/A | N/A | N/A |
| **RLS & `FORCE RLS`** | N/A | N/A | Supported by official docs | Supported by official docs | N/A | N/A | N/A |
| **Restricted App Role (`NOBYPASSRLS`)** | N/A | N/A | Supported by official docs | Supported by official docs | N/A | N/A | N/A |
| **Alembic & SQLAlchemy** | **Verified** locally | Likely compatible (ARM64 Python 3.12 wheels available) | Supported via Session/Direct TLS | Supported via Direct TLS (`port 5432`) | N/A | N/A | N/A |
| **Transaction-local RLS + `statement_timeout`** | **Verified** in code (`session.py`) | Likely compatible | Supported via direct/Supavisor Session mode (`5432`); avoid Supavisor Transaction mode for startup `options` | Supported via Direct `5432`; **worker 2s polling exhausts free `100 CU-hrs`** unless interval raised | N/A | N/A | N/A |
| **S3 Presigned URLs & SSE** | N/A | N/A | N/A | N/A | Supported (`AES256` / managed SSE; keep `S3_KMS_KEY_ID=""`) | N/A | N/A |
| **Private Network Access** | **Verified** (`docker-compose.yml` bridge for `clamav:3310`) | Supported (Docker bridge + VCN NSGs) | TLS `sslmode=require` over Internet (restrict DB user/passwords) | TLS `sslmode=require` | Private bucket + IAM API token | Edge CDN only | Public HTTPS JWKS + OIDC |
| **Background Worker & ClamAV `>=2 GB`** | **Verified spec** (`4 GB` RAM fits `uvicorn` + `worker` + `clamd` cleanly) | **Supported spec** (`12 GB` RAM free, capacity-constrained) | N/A | N/A | N/A | **Unsupported** (static) | N/A |
| **OIDC PKCE (`S256`)** | N/A | N/A | N/A | N/A | N/A | Compatible (SPA static assets) | **Supported by official docs** |
| **HTTPS & Backup/Restore** | Caddy/Cloudflare TLS | Caddy/Cloudflare TLS | Free lacks managed daily backup -> **use `pg_dump` to R2** | 6h–24h history limited on free -> **use `pg_dump` to R2** | Bucket versioning + lifecycle rules supported | Automatic HTTPS | Managed |

---

## 4. Provider Combinations & Final Choice

### Combination A — Maximum Free-Tier (`₹0/month` nominal)
- **Stack:** Cloudflare Pages Free (`₹0`) + Cloudflare R2 Free (`₹0`, card required) + Auth0 Free (`₹0`) + Supabase Free (`ap-south-1`, `₹0`) + **Oracle Cloud Always Free Ampere (`2 OCPU, 12 GB RAM`, Mumbai/Singapore, `₹0`, card required)** running Backend + Worker + ClamAV.
- **Pros:** Genuine `₹0` monthly cash spend; full `12 GB` RAM for `clamd`; low-latency Mumbai region.
- **Cons / Risks:** Severe Oracle Free Tier `"Out of host capacity"` provisioning blockers in India/Singapore, risk of Oracle reclaiming idle instances, and Supabase Free 7-day auto-pause + lack of managed daily DB backups.
- **Status:** **CONDITIONALLY RECOMMENDED** if you already obtain an Oracle Always Free A1 instance cleanly; otherwise **blocked by host capacity**.

### Combination B — Recommended Low-Budget Staging (`~₹730/month` incl. GST & forex — within `₹0–₹1,000`)
- **Stack:**
  - **Frontend:** Cloudflare Pages Free (`₹0`)
  - **Object Storage:** Cloudflare R2 Free (`₹0`, `10 GB`, card required, zero egress)
  - **OIDC:** Auth0 Free (`₹0`, `25,000 MAU`, RS256 JWKS + PKCE SPA)
  - **PostgreSQL 16:** **Supabase Free (`ap-south-1` Mumbai, `₹0`, `500 MB`, direct/session mode TLS) + automated nightly encrypted `pg_dump` uploaded to Cloudflare R2** (eliminates managed-backup gap & auto-pauses DB only if completely untouched >7 days; daily `pg_dump` + worker activity keeps staging naturally awake when needed!).
  - **Backend + Worker + ClamAV:** **Hetzner Cloud `CX23` (`2 vCPU, 4 GB RAM, 40 GB NVMe`, Germany/Finland @ `€5.99/mo` ≈ `₹710–₹745/mo` incl. 18% GST + forex)** running Docker Compose (`backend` + `worker` + private `clamav` w/ `ConcurrentDatabaseReload no` + Caddy auto-HTTPS).
- **Why Recommended:** First reliable configuration under `₹1,000/month` with **guaranteed 4 GiB non-sleeping RAM** so ClamAV (`1.5–2 GiB`), FastAPI (`~250 MB`), and Python worker (`~200 MB`) never OOM or cold-start fail, while keeping database, OIDC, static CDN, and encrypted object storage on independent managed free tiers (`₹0`).
- **Status:** **RECOMMENDED — technically suitable and within ₹0–₹1,000/month budget** (with India latency `~140ms` EU->Mumbai DB roundtrip documented honestly; flip to Option C for India-only residency).

### Combination C — Reliability-First Private Beta / Pre-Prod Comparison (`~₹5,800–₹6,500/month` incl. GST)
- **Stack:** Cloudflare Pages (`₹0`) + AWS S3 / Cloudflare R2 (`~₹100`) + Auth0 Free (`₹0`) + **Supabase Pro (`$25/mo`, Mumbai `ap-south-1`, automated daily backups, no 7-day pause)** + **DigitalOcean `4 GB` Droplet in Bangalore (`$24/mo`) or AWS Lightsail `4 GB` Mumbai (`$24/mo`)** -> **`~$49–$51/mo` base ≈ `₹5,500–₹5,800/mo` incl. 18% GST & forex**.
- **Why Deferred:** Exceeds initial `₹1,000/mo` ceiling by ~5.5x solely to place the `4 GB` compute node in India (`Bangalore`/`Mumbai`) and gain managed DB backups/no-pause SLA; adopt when onboarding real pilot customers.
