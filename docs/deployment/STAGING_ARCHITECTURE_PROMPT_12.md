# INHERIT — Recommended Staging Architecture Blueprint (Prompt 12)

> [!WARNING]
> **Revised in Prompt 12.1 (2026-12-09) — Technical & Operational Amendments Required Before Provisioning:**
> - **Host Profile (`CX23` 4 GB):** `CONDITIONALLY SAFE WITH STRICT CONCURRENCY LIMITS` — requires `ConcurrentDatabaseReload no`, `MaxThreads 2`, single-worker `uvicorn`, `DB_POOL_SIZE=4`, `2 GB` swapfile, and passing the target-host reload benchmark before opening to testers (upgrade trigger: `CX33` `8 GB` at `~₹1,156/mo`).
> - **Supabase Routing:** Connect via **Supavisor Session Mode (`port 5432`)** with `<role>.<project_ref>` usernames for IPv4 compatibility.
> - **R2 Recovery:** R2 lacks native S3 Bucket Versioning; implement daily encrypted `pg_dump` + append-only secondary R2 backup bucket via `rclone copy` (`S3_KMS_KEY_ID=""`).
> - **Authoritative Blueprint & Runbook:** See [INFRASTRUCTURE_RESOURCE_FEASIBILITY_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/INFRASTRUCTURE_RESOURCE_FEASIBILITY_PROMPT_12_1.md), [POSTGRESQL_AND_OBJECT_STORAGE_VERIFICATION_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/POSTGRESQL_AND_OBJECT_STORAGE_VERIFICATION_PROMPT_12_1.md), and [LOW_BUDGET_STAGING_RUNBOOK_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/LOW_BUDGET_STAGING_RUNBOOK_PROMPT_12_1.md). Historical Prompt 12 blueprint preserved below.

**Selected Architecture:** **Option B — Single Hetzner `CX23` (`4 GB` Docker Host) + Managed Serverless Free Tiers (Cloudflare Pages, Cloudflare R2, Supabase Mumbai PG 16, Auth0 OIDC)**  
**Estimated Monthly Landed Cost:** **~₹727 / month** (incl. 18% IGST & forex) — strictly within `₹0–₹1,000/month`.

---

## 1. Network Boundaries & Architecture Diagram

```mermaid
flowchart TB
    Browser["Pilot Browser (HTTPS / India)"] -->|"TLS 1.3 (Unlimited Static Free)"| Pages["Cloudflare Pages Free (Vite SPA + /auth/callback)"]
    Browser -->|"OIDC Auth Code + PKCE (S256, state, nonce)"| Auth0["Auth0 Free Tenant (RS256 JWKS, 25k MAU)"]
    Browser -->|"REST API + Bearer JWT over HTTPS"| Proxy["Caddy TLS Reverse Proxy (Port 443)"]

    subgraph Hetzner["Hetzner CX23 Host (2 vCPU, 4 GB RAM, Docker Private Bridge)"]
        Proxy -->|"localhost:8000"| API["FastAPI Backend Container (non-root inherit:10001)"]
        API -->|"Private TCP zINSTREAM (clamav:3310 NEVER PUBLIC)"| ClamAV["ClamAV Container (clamd + freshclam, ConcurrentDatabaseReload=no, ~1.8 GB cap)"]
        Worker["Worker Container (python -m worker.runner, non-root)"]
        BackupJob["Daily Encrypted pg_dump Cron Container/Timer"]
    end

    API -->|"JWKS Fetch (HTTPS)"| Auth0
    API -->|"Pooled Direct/Session TLS (sslmode=require, inherit_app NOBYPASSRLS)"| Supabase["Supabase Free PG 16 (Mumbai ap-south-1, FORCE RLS)"]
    Worker -->|"Per-Tenant tenant_transaction RLS Poll"| Supabase
    API -->|"S3 Put/Get/Delete + <=120s Presigned URL (HTTPS)"| R2["Cloudflare R2 Private Bucket (10 GB Free, Zero Egress)"]
    BackupJob -->|"pg_dump --format=custom + AES/age Encrypt"| R2
    API -->|"Gated AI (ALLOW_STAGING_MOCK_AI=true initially)"| AI["MockAIProvider (₹0) / Verified Commercial AI (Gate G6)"]
```

---

## 2. Region & Communication Justification

1. **Supabase PG 16 in Mumbai (`ap-south-1`):** Keeps primary relational data inside India, supports PostgreSQL 16 + custom `inherit_migrator` & `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) roles + `FORCE ROW LEVEL SECURITY`, and provides Session Mode (`port 5432`) compatible with transaction-local `set_config(..., true)` and `statement_timeout`.
2. **Hetzner `CX23` in Germany/Finland (`fsn1`/`nbg1`/`hel1`):** Hosts `Caddy` (TLS edge termination), `backend`, `worker`, and private `clamav` on an internal Docker bridge (`clamav:3310` is **never** bound to a public host interface!). Running ClamAV in EU saves ~₹2,000/month over Singapore/Mumbai `4 GB` VPS pricing (`$24/mo`).
   - *Latency impact:* Each browser -> EU API -> Mumbai DB call adds `~140–170 ms` roundtrip vs same-region Mumbai (`~20–40 ms`). Completely acceptable for 2–5 staging testers; swap compute to Bangalore/Mumbai (`Option C`) before commercial pilot!
   - *Data residency note:* Uploaded document bytes transit the EU compute node for ClamAV scanning before storage in Cloudflare R2 (use synthetic data ONLY until user confirms residency/DPA expectations!).
3. **Cloudflare Pages & Cloudflare R2:** Global Edge serving in Indian PoPs (`BOM`/`DEL`/`MAA`) for SPA bundles and signed R2 object downloads (`<= 120s` presigned URLs after RBAC + `scan_status=='clean'` + `scan_checksum == checksum`).

---

## 3. Preserved Security & Reliability Controls

- **PostgreSQL Tenant Isolation:** `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) runs API and worker transactions; `inherit_migrator` runs Alembic (`0001`–`0005`) only during deploy.
- **ClamAV Quarantine Enforcement:** `ClamAVMalwareScanner` scans via private `clamav:3310`; `ConcurrentDatabaseReload no` + `MaxThreads 2` caps peak RAM at `~1.8 GiB`, leaving `>2 GiB` for OS, Caddy, FastAPI, and Worker. Outages fail closed (`HTTP 503`); `infected` is terminal.
- **Backup Strategy (Compensating for Supabase Free):** Daily cron runs `pg_dump` (custom format), encrypts with a separate backup passphrase, uploads to a dedicated `backups/` R2 prefix with Bucket Versioning enabled (`30–90` day lifecycle), and tests restore quarterly/pre-beta against a disposable DB (`RPO <= 24h`, `RTO <= 60 min`).
- **Protected Observability:** `/api/v1/health` and `/api/v1/ready` monitored via UptimeRobot/Cloudflare health check (Free); `GET /api/v1/metrics` protected by `METRICS_AUTH_TOKEN` or `METRICS_OPERATOR_SUBJECTS`; JSON logs drained to lightweight file rotation or free Logtail/Grafana Cloud tier.
