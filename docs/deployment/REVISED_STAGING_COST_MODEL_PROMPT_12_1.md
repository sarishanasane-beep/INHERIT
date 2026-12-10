# INHERIT — Reconciled Staging Cost Model in INR (Prompt 12.1)

> [!NOTE]
> **Superseded in Prompt 12.2 (2026-12-10) — Historical Model Preserved Below:** Corrected Hetzner Primary IPv4 math (`CX23 €5.49 + €0.50 = €5.99 ≈ ₹729/mo`, `CX33 €8.49 + €0.50 = €8.99 ≈ ₹1,095/mo`) and Backblaze B2 alternative pricing are now consolidated in [FINAL_STAGING_ARCHITECTURE_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_ARCHITECTURE_PROMPT_12_2.md) and [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md).

**Date:** 2026-12-09  
**Exchange Rates & Tax Basis:**
- Early Dec 2026 RBI Reference: `1 USD = ₹93.04` (`€1 ≈ $1.082 USD ≈ ₹100.7 INR`)
- India OIDAR / Foreign SaaS Tax: **+18% IGST** (individual without GSTIN) + **~2.5% bank forex markup** (`~1.21x` multiplier on base EUR/USD invoices)

> [!IMPORTANT]
> **Reconciliation Correction vs Prompt 12 (`₹727/mo`):** Prompt 12 omitted Hetzner's **`+€0.50/month` Primary IPv4 fee** and **`+20%` optional VM backup surcharge**, and did not price the **`8 GB` `CX33`** tier needed for headroom without strict concurrency throttling. Below is the exact reconciled breakdown.

---

## 1. Line-by-Line Monthly & Annual Pricing Comparison

| Cost Component | Option A (`₹0` Experimental: Oracle Free ARM) | Option B1 (`CX23` 4 GB IPv6-Only w/ CF Proxy — Zero IPv4 Fee) | **Option B2 (`CX23` 4 GB + Primary IPv4 — Reconciled Base)** | **Option B3 (`CX33` 8 GB + Primary IPv4 — Recommended Headroom Tier)** |
| --- | ---: | ---: | ---: | ---: |
| Compute Base (`Hetzner` / `Oracle`) | `€0.00` (`₹0`) | `€5.99` (`₹603`) | `€5.99` (`₹603`) | **`€8.99`** (`₹905`) |
| Primary IPv4 Address (`+€0.50/mo`) | `₹0` | `€0.00` *(IPv6-only)* | `€0.50` (`₹50`) | **`€0.50`** (`₹50`) |
| Hetzner Auto Backups (`+20%`, optional) | `₹0` | `₹0` *(R2 pg_dump only)* | `₹0` *(or `+€1.20` = `₹121` optional)* | `₹0` *(or `+€1.80` optional)* |
| Supabase Free PG 16 (`ap-south-1`, `<=500 MB`) | `₹0` | `₹0` | `₹0` | `₹0` |
| Cloudflare Pages + R2 (`<=10 GB`) + R2 Backup Prefix | `₹0` *(card req)* | `₹0` *(card req)* | `₹0` *(card req)* | `₹0` *(card req)* |
| Auth0 Free OIDC (`<=25k MAU`) + `MockAIProvider` | `₹0` | `₹0` | `₹0` | `₹0` |
| Logs & Monitoring (`stdout JSON` + Free Uptime check) | `₹0` | `₹0` | `₹0` | `₹0` |
| **Subtotal Base (INR)** | **`₹0`** | **`₹603`** | **`₹653`** | **`₹955`** |
| **18% IGST + ~2.5% Bank Forex Markup** | `₹0` | `+₹127` | `+₹137` | **`+₹201`** |
| **TOTAL REALISTIC MONTHLY (INR)** | **`₹0 / mo`** | **`~₹730 / mo`** | **`~₹790 / mo`** *(~₹936 w/ VM backups)* | **`~₹1,156 / mo`** *(just ₹156 above ₹1,000)* |
| **TOTAL ANNUAL (INR)** | `₹0 / yr` | `~₹8,760 / yr` | `~₹9,480 / yr` | `~₹13,872 / yr` |

*(Optional custom `.in`/`.dev` domain adds `~₹500–₹1,200/yr` ≈ `₹42–₹100/mo` later; free `*.pages.dev` & nip.io / subdomain alternatives avoid domain expense initially. Live commercial AI inference remains strictly separated: `MockAIProvider = ₹0`, `BharatCode Pro = ₹999/mo` only after Gate G6 clearance.)*

---

## 2. Best / Realistic / Worst-Case Budget Scenarios (INR/month)

| Case | Scenario | Monthly Total (INR) | Drivers |
| --- | --- | ---: | --- |
| **Best Case** | Oracle Always Free ARM `12 GB` claimed + Free Tiers (or `CX23` IPv6-only) | **`₹0`** *(or **`₹730`**)* | Zero paid compute or IPv4; `<=500 MB` DB, `<=10 GB` R2 |
| **Realistic Budgeted Case (`Option B2`)** | `CX23` (`4 GB` + IPv4 + strict ClamAV limits) + Free DB/R2/Auth0/CDN + `pg_dump` to R2 | **`~₹790 / mo`** | **Inside `₹1,000/mo` budget** (adds `+₹85/mo` only if buying optional domain; `+₹146/mo` if enabling Hetzner VM backups -> `₹936/mo`, STILL `<₹1,000`!) |
| **Headroom-Safe Minimum (`Option B3`)** | `CX33` (`8 GB` + IPv4 — eliminates 4 GB OOM tension) + Free DB/R2/Auth0/CDN | **`~₹1,156 / mo`** | Exceeds `₹1,000` ceiling by **`~₹156/mo`** purely for `8 GB` RAM safety margin (`Recommended if target-host CX23 stress test hits >=85% RAM`) |
| **Worst Case / Scale Jump (`Option C`)** | Exceeding `500 MB` DB (`Supabase Pro $25/mo`) or moving `4 GB` compute to India (`$24/mo`) + BharatCode Pro (`₹999/mo`) | **`₹3,600 – ₹6,500+ / mo`** | Paid DB + India VM + commercial AI |

---

## 3. Cost Overrun Triggers & Controls

1. **ClamAV OOM forcing upgrade to `8 GB` (`CX33`):** Adds **`+₹366/mo`** (`₹790 -> ₹1,156/mo`). Mitigation: tune `ConcurrentDatabaseReload no`, `MaxThreads 2`, `1` uvicorn worker, and run Prompt 12.1 target-host stress test first.
2. **Exceeding `500 MB` Supabase DB Free Cap:** Jumps DB from `₹0` to **`~₹2,813/mo` (`$25/mo` Supabase Pro)**. Mitigation: enforce `max_upload_bytes <= 10 MiB`, purge old test artifacts periodically in staging, store binaries strictly in R2.
3. **Enabling Hetzner Snapshot Retention (`€0.0143/GB/mo`):** Negligible for 1–2 snapshots (`<₹60/mo`), delete stale snapshots after upgrades.
4. **R2 Class A / Storage Overages:** Keep staging uploads `<5 GB` active + `<4 GB` backup copies (`<10 GB` free total) and disable aggressive client retry loops.
