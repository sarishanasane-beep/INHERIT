# INHERIT — Final Provider & INR Cost Comparison (Prompt 12.4)

**Date:** 2026-12-10  
**Target Budget:** `₹0 – ₹1,000 INR / month` (with transparent fallback pricing if target-host benchmarking requires `8 GB` RAM)  
**Currency & Tax Basis:** EUR/USD rates + `18%` Indian GST/IGST on foreign cloud SaaS/IaaS + `~2.5%` bank forex markup (total `~1.21x` tax/FX factor on net invoice; all prices verified from public provider pricing in Prompt 12.1–12.4 research, clearly marked **Estimated / Calculated**).  

---

## 1. Monthly Staging Stack Comparison (Compute + DB + Storage + Auth + Edge)

| Option | Compute Node & Region | RAM / vCPU / Disk | Base Monthly Price | Estimated Landed INR / Month (w/ 18% GST + ~2.5% FX) | Card / Deposit Required? | Staging Fit & Verdict |
|---|---|---:|---:|---:|---|---|
| **Architecture C Primary: Hetzner `CX23`** | Falkenstein / Helsinki (`EU`) + 1 Primary IPv4 | `4 GB` / `2 vCPU` / `40 GB NVMe` | `€5.49` + `€0.50` IPv4 = **`€5.99/mo`** (`+€1.10` if optional VM snapshot backups enabled) | **`~₹729/mo`** (`~₹863/mo` w/ VM auto-backups) | Verification / payment method required by Hetzner | **PRIMARY CANDIDATE** — Fits under `₹1,000/mo` **only** via Architecture C (`CLAMAV_NO_FRESHCLAMD=true`, `03:15 IST` reload, `2 GB` emergency swap) and must pass [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) (`<= 3,150 MiB` physical RAM) |
| **Architecture C Fallback: Hetzner `CX33`** | Falkenstein / Helsinki (`EU`) + 1 Primary IPv4 | `8 GB` / `4 vCPU` / `80 GB NVMe` | `€8.49` + `€0.50` IPv4 = **`€8.99/mo`** | **`~₹1,095/mo`** (`+₹95` above `₹1,000` target) | Verification / payment method required | **IMMEDIATE FALLBACK** — Exceeds `₹1,000/mo` by `~₹95/mo`, eliminates memory margin anxiety (`~3,800+ MiB` spare physical RAM) |
| **Hetzner ARM (`CAX11` / `CAX21`)** | Falkenstein / Helsinki (`EU`) + 1 Primary IPv4 | `CAX11`: `4 GB`, `2 ARM` / `CAX21`: `8 GB`, `4 ARM` | `CAX11`: `~€5.99–6.49/mo`; `CAX21`: `€10.49/mo` | `~₹729–₹790/mo` (`CAX11`); `~₹1,278/mo` (`CAX21`) | Same as above | Viable ARM alternative (`clamav/clamav:1.4` multi-arch); `CX33` beats `CAX21` in INR |
| **Hetzner Singapore (`CPX12`+)** | Singapore (`SIN`) | Higher regional tier (`20–40%` APAC markup; CX/CAX limited) | Starts `€15.99/mo`+ | `~₹1,947+/mo` | Same as above | Too expensive for ₹1,000 staging cap |
| **India VPS (`DO BLR1` / `AWS Lightsail Mumbai`)** | Bengaluru / Mumbai (`IN`) | `4 GB` / `2 vCPU` (`8 GB` Lightsail = `$44/mo`) | `$24.00/mo` (`8 GB`: `$44.00/mo`) | **`~₹2,700/mo`** (`8 GB`: `~₹4,950/mo`) | Payment card required | Eliminates `~135 ms` EU-India RTT, but `2.7x–5x` over budget |
| **Oracle Cloud Free Tier (`ARM`)** | Mumbai / Hyderabad (`IN`) | Up to `24 GB` RAM / `4 OCPU` (`Always Free`) | `₹0` compute | **`₹0/mo`** (subject to tenancy rules) | Card verification hold required; strict out-of-capacity & idle-reclamation policies | Useful ONLY as secondary/experimental host; unreliable `ARM` availability in Indian regions |

---

## 2. Supporting Services Cost Matrix (Shared Across Primary & Fallback)

| Layer | Service | Plan | Monthly Cost (Net / Landed INR) | Notes & Known Quotas |
|---|---|---|---:|---|
| **Database** | Supabase Managed PostgreSQL 16 | Free Tier (`ap-south-1` Mumbai) | **`₹0`** | `500 MB` storage, `15` max Session Mode (`5432`) clients, pauses after `7` days of zero DB activity unless active/upgraded; **`$25/mo` (~`₹2,810/mo`) Pro** removes pause & raises storage |
| **Object Storage (Live)** | Cloudflare R2 or Backblaze B2 | `10 GB` Free Tier | **`₹0`** | R2: `1M` Class A / `10M` Class B ops free, no native versioning; B2: `10 GB` free (`$0.00695/GB/mo` above `10 GB`), native Bucket Versioning + Object Lock |
| **Object Storage (Backup)** | Backblaze B2 (or second R2 bucket) | Within/above `10 GB` free | **`₹0 – ~₹8/mo`** | Encrypted daily DB dump + append-only objects; `~₹0` under `10 GB` |
| **Frontend Hosting** | Cloudflare Pages | Free Tier | **`₹0`** | Unlimited bandwidth, automatic TLS (`CDN`), SPA static dist (`~377 kB` uncompressed built assets) |
| **Authentication** | Auth0 (or Cognito / Google OIDC) | Free Tier | **`₹0`** | Up to `25,000 MAU`, standard OIDC + PKCE supported |
| **AI Provider** | BharatCode / Approved Enterprise LLM | Token-metered (optional; `mock` for CI/offline smoke) | **`₹0 – ~₹500/mo`** | **Gate:** Personal/individual subscriptions disallowed as multi-user gateway; enable live AI key ONLY after verifying commercial/DPA terms or per-user API policy |

---

## 3. Best / Realistic / Worst-Case Monthly & Annual INR Projection

*(Assuming existing personal domain or `.pages.dev` + subdomain DNS via Cloudflare Free DNS; adding a `.com` domain adds `~₹1,050/year` or `~₹88/month` amortized.)*

| Scenario | Monthly Components | Total Monthly INR | Total Annual INR |
|---|---|---:|---:|
| **Best Case (`Architecture C` on `CX23`)** | `CX23` (`~₹729`) + Supabase Free (`₹0`) + R2/B2 Free (`₹0`) + Pages Free (`₹0`) + Auth0 Free (`₹0`) + Minimal AI dev budget (`₹0` / `mock` until approved) | **`~₹729 / mo`** | **`~₹8,748 / yr`** |
| **Realistic Case (`CX23` + VM Snapshots + Light AI Testing)** | `CX23` (`~₹729`) + Hetzner VM Backups (`~₹134`) + Small R2/B2 overage (`~₹20`) + Controlled API test spend (`~₹100`) | **`~₹983 / mo`** *(stays under `₹1,000/mo`)* | **`~₹11,796 / yr`** |
| **Fallback / Peak-Load Case (`CX33` `8 GB` Upgrade)** | `CX33` (`~₹1,095`) + Hetzner VM Backups (`~₹207`) + Supabase Free (`₹0`) + R2/B2 (`~₹20`) | **`~₹1,322 / mo`** (`~₹1,095` w/o Hetzner backups, or `+₹95` over ₹1k) | **`~₹13,140 – ₹15,864 / yr`** |
| **Supabase Free Pause Eliminated (Future Paid Beta)** | `CX33` (`~₹1,095`) + Supabase Pro (`~₹2,810`) + R2/B2 (`~₹100`) | **`~₹4,005 / mo`** *(post-staging beta only)* | **`~₹48,060 / yr`** |

---

## 4. Final FinOps Recommendation

1. Start pilot provisioning ONLY when ready on **`Hetzner CX23` (`€5.99/mo ≈ ₹729/mo`)** with **Architecture C** (`CLAMAV_NO_FRESHCLAMD=true`, `03:15 IST` `stop -> freshclam -> start`).
2. Immediately execute [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) on first boot before opening staging to any human tester.
3. **Hard Escalation Rule:** If `CX23` peak physical RAM exceeds **`3,150 MiB`**, swap usage grows continuously under `2x` concurrent `10 MiB` uploads, or any OOM event appears in `dmesg`, **resize cleanly to `Hetzner CX33` (`8 GB`, `~₹1,095/mo`)** before inviting beta users rather than ever disabling ClamAV or reducing `TestDatabases yes`.
