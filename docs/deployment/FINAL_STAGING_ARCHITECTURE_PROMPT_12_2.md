# INHERIT — Final Low-Budget Staging Architecture Options & Recommendation (Prompt 12.2)

> [!WARNING]
> **Prompt 12.3 Critical Audit Update (2026-12-10):** See [POST_PROMPT_12_3_CRITICAL_CONFIGURATION_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_3_CRITICAL_CONFIGURATION_AUDIT.md). Honest host memory accounting (including Linux OS, Docker, Caddy, `freshclam TestDatabases yes` + cgroup page cache, and physical emergency reserve without counting swap) places worst-case `CX23` `4 GB` peak demand at **`~3,700–4,300+ MiB` (> `~3,840 MiB` usable RAM)**. **`CX33` (`8 GB`, `~₹1,095/month`) is the minimum physically comfortable staging host**; `CX23` (`~₹729/month`) is strictly **experimental / requires live target-host `freshclam` OOM verification before any tester onboarding**.

**Date:** 2026-12-10  
**Exchange Rate & Tax Assumptions:** `1 USD = ₹93.04`, `€1 ≈ ₹100.7 INR`, `+18% IGST` (foreign OIDAR without GSTIN) + `~2.5% bank forex markup` (`~1.21x` landed multiplier). Official EUR/USD rates verified `2026-12-10`; INR landed amounts are **Calculated + Estimated tax/forex**.

---

## 1. Three Staging Architectures Evaluated

### Architecture A — Experimental Minimum Cost (`₹0/month`)
- **Stack:** Oracle Cloud Always Free Ampere A1 (`2 OCPUs, 12 GB RAM`) + Supabase Free (`ap-south-1`, `500 MB`) + Cloudflare Pages + Cloudflare R2 (`10 GB`) + Auth0 Free (`25k MAU`) + `MockAIProvider`.
- **Regions / Path:** Browser -> CF Pages / Auth0 -> OCI Mumbai/Hyderabad VM (Nginx/Caddy + FastAPI + Worker + ClamAV `1.4`) -> Supavisor `5432` & R2/B2.
- **Memory & DB Budgets:** `12 GB` RAM (`>9 GB` free reserve); `API (3+2) + Worker (1+1) = 7 <= 15` Supavisor slots.
- **Severe Limitations (`Experimental Only`):** OCI Always Free Ampere A1 (`Out of host capacity` common in Mumbai/Hyderabad); verification credit/debit card required; Supabase Free pauses after `7` days inactivity with no managed WAL backups. **Must NOT be relied upon unless provisioned capacity succeeds.**

### Architecture B — Recommended Under-₹1,000 Staging (`CX23` `4 GB` EU = `~₹729/month`, w/ `CX33` `8 GB` Fallback = `~₹1,095/month`)
- **Stack:** **Hetzner Cloud `CX23`** (`2 vCPU, 4 GB RAM, 40 GB NVMe, Falkenstein/Helsinki`) + native **Caddy TLS** + hardened [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml) (`backend` `450m`, `worker` `380m`, `clamav` `2100m` w/ `ConcurrentDatabaseReload no`, `MaxThreads 2`, `MaxQueue 8`) + **Supabase Free (`ap-south-1`)** via **Supavisor Session Mode (`5432`)** (`7` max app conns <= `15` pool slots) + **Cloudflare Pages** + **Cloudflare R2 (`10 GB`)** (`S3_KMS_KEY_ID=""` + scoped R2 token + separate write-only secondary backup bucket `inherit-staging-backups` via [staging_backup.sh](file:///D:/Projects/INHERIT/scripts/staging_backup.sh)) + **Auth0 Free** + **`MockAIProvider`** (`ALLOW_STAGING_MOCK_AI=true`).
- **Network Diagram:**
```mermaid
flowchart TB
    U["Staging Users (India)"] -->|"TLS 1.3"| CF["Cloudflare Pages Free (SPA + /auth/callback)"]
    U -->|"OIDC + PKCE (S256)"| IdP["Auth0 Free (JWKS RS256/ES256)"]
    U -->|"HTTPS + Bearer JWT"| Caddy["Host Caddy TLS (:443 -> 127.0.0.1:8000)"]
    subgraph VM["Hetzner CX23 (4 GB RAM, 40 GB NVMe + 2 GB Emergency Swap) / CX33 Fallback"]
      Caddy --> API["FastAPI Backend (--workers 1, mem 450m, cap_drop ALL, ro root)"]
      API -->|"zINSTREAM (Bounded 2 slots, 10s)"| AV["ClamAV 1.4 Container (mem 2100m, Reload=no, MaxThreads=2)"]
      Cron["03:00 IST Cron: pg_dump + age encrypt + rclone copy"]
      Worker["Worker Runner (poll=10s, mem 380m, pool=1+1)"]
    end
    API -->|"Supavisor Session :5432 IPv4 (pool=3+2)"| PG["Supabase Free PG 16 (Mumbai, FORCE RLS, NOBYPASSRLS)"]
    Worker -->|"Supavisor Session :5432 IPv4 (pool=1+1)"| PG
    API -->|"S3v4 HTTPS + AES256"| R2["Cloudflare R2 Private Bucket (10 GB Free)"]
    Cron -->|"age .dump.age + append-only objects (no --delete)"| R2B["R2 Backup Bucket (Write-Only Token; Decrypt Key Offline)"]
```
- **Known Limitations:**
  1. `CX23` (`~3,005–3,135 MiB` estimated peak vs `~3,840 MiB` usable) is **CONDITIONALLY SAFE** and must pass the Section 9 target-host reload + concurrent upload test (`<= 3,200 MiB` RAM, `0` OOMs); otherwise resize immediately to **`CX33` (`8 GB`, `~₹1,095/mo`)**.
  2. Cross-region RTT (`~150 ms` Mumbai↔EU *Estimated*) adds `~0.75–2.6s` per multi-query API call (`benchmark_local.py`: `5–17` queries).

### Architecture C — Reliability-First Beta/Production (`~₹3,600–₹6,500+/month`)
- **Stack:** Dedicated India `ap-south-1` `8 GB` compute (`AWS Lightsail 8 GB Mumbai = $44/mo` or `DO/cloud 4+4 GB` separated scanner + API) + **Supabase Pro (`$25/mo`, daily backups + PITR, zero pause)** + **Backblaze B2 / AWS S3 Mumbai** (native Bucket Versioning + Object Lock) + **Auth0** + commercial AI with written ZDR/DPA (`Gate G6`).
- **What Extra Cost Buys:** `<30 ms` in-region DB RTT, continuous WAL PITR, `0` auto-pause risk, dedicated scanner isolation (`Zero OOM tension`), and legal AI SLA.

---

## 2. Reconciled Monthly & Annual Cost Matrix (INR)

| Architecture / Scenario | Official Base + IPv4 | Subtotal INR | Est. IGST (18%) + Forex (~2.5%) | Monthly Total (INR) | Annual Total (INR) | Verdict |
|---|---|---:|---:|---:|---:|---|
| **Arch A (Best-Case Experimental):** Oracle Free ARM + Free Tiers | `₹0` | `₹0` | `₹0` | **`₹0`** | `₹0` | Experimental (capacity unguaranteed) |
| **Arch B-IPv6:** `CX23` IPv6-only (`€5.49`) + Free Tiers | `€5.49` | `~₹553` | `+₹116` | **`~₹669`** | `~₹8,028` | Fragile without IPv4 Docker routing |
| **Arch B (`CX23 + IPv4`, Recommended Target <= ₹1k):** `€5.49 + €0.50` | **`€5.99`** | **`~₹603`** | **`+₹126`** | **`~₹729`** *(w/ optional VM backups +€1.10: ~₹863)* | **`~₹8,748`** | **Best Under-₹1,000 Architecture** *(Target-host RAM test gated)* |
| **Arch B-Headroom (`CX33 8 GB + IPv4`):** `€8.49 + €0.50` | **`€8.99`** | **`~₹905`** | **`+₹190`** | **`~₹1,095`** | `~₹13,140` | **Minimum Low-Risk RAM Fallback** (`+₹95/mo` above ₹1k) |
| **India `4 GB` Compute (`DO BLR1` / `Lightsail Mumbai`)** | `$24.00` | `~₹2,233` | `+₹467` | **`~₹2,700`** | `~₹32,400` | Over budget (`2.7x`) |
| **Arch C (Worst / Production-Ready):** India 8 GB + Supabase Pro (`$25`) + Commercial AI (`~₹999+`) | `$69+` / `₹999+` | `~₹6,400+` | Tax incl. | **`~₹3,600–₹7,500+`** | `~₹43k–₹90k+` | Out of initial ₹1,000 staging scope |

**Backblaze B2 Note:** Substituting **Backblaze B2 (`10 GB` free, native Bucket Versioning + Object Lock, `$0.00695/GB/mo` above 10 GB)** for Cloudflare R2 remains `₹0/mo` for staging and eliminates R2's zero-versioning workaround cleanly if preferred.
