# INHERIT — Staging Cost Model in INR (Prompt 12)

> [!WARNING]
> **Superseded Cost Estimates — Revised in Prompt 12.1 (2026-12-09):**
> Prompt 12's `~₹727/mo` omitted Hetzner's `+€0.50/mo` Primary IPv4 fee and did not price the `8 GB` `CX33` fallback (`~₹1,156/mo`) or Hetzner/R2 backup growth. Use [REVISED_STAGING_COST_MODEL_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/REVISED_STAGING_COST_MODEL_PROMPT_12_1.md) as the authoritative INR cost baseline (**Option B2 `CX23 + IPv4`: `~₹790/mo`**; **Option B3 `CX33 8 GB + IPv4`: `~₹1,156/mo`**). Original Prompt 12 calculations are preserved below for audit traceability.

**Research Date:** 2026-12-09  
**Budget Ceiling:** **₹0 – ₹1,000 INR / month**  
**Exchange Rate Assumptions (December 2026):**
- USD/INR RBI/FBIL Reference Rate (early Dec 2026): **₹93.04 / USD** (spot ~₹92.54–₹92.58)
- EUR/USD parity estimate (`€5.99 ≈ $6.48 USD` per live provider quote): **€1 ≈ ₹100.5–₹102.0 INR** -> **`€5.99 ≈ ₹603/mo` base**
- **India Taxes & Card Fees:**
  - **+18% IGST** on foreign OIDAR/cloud SaaS billed to an Indian individual without GSTIN (recoverable only if registered with GSTIN via ITC).
  - **+~2.5% Bank Forex Markup** (typical range `1.5%–3.5%`) on USD/EUR card billing.
  - **Effective landed multiplier:** `1 USD ≈ ₹93.04 * 1.18 * 1.025 ≈ ₹112.53 INR`.

---

## 1. Monthly & Annual Infrastructure Cost (Recommended Option B)

| Component | Provider & Tier | Base Currency Cost | Base INR | IGST (18%) + Forex (~2.5%) | Monthly Total (INR) | Annual Total (INR) |
| --- | --- | --- | --- | --- | --- | --- |
| **Frontend Hosting** | Cloudflare Pages Free | `$0.00` | `₹0` | `₹0` | **`₹0`** | `₹0` |
| **Object Storage** | Cloudflare R2 Free (`<=10 GB`) | `$0.00` | `₹0` | `₹0` | **`₹0`** *(card required)* | `₹0` |
| **Managed PostgreSQL 16** | Supabase Free (`ap-south-1`, `<=500 MB`) | `$0.00` | `₹0` | `₹0` | **`₹0`** | `₹0` |
| **OIDC Authentication** | Auth0 Free (`<=25k MAU`) | `$0.00` | `₹0` | `₹0` | **`₹0`** | `₹0` |
| **Backend + Worker + ClamAV** | Hetzner Cloud `CX23` (`4 GB RAM, 40 GB NVMe`) | `€5.99` (~`$6.48`) | `₹603` | `+₹109 IGST + ₹15 forex` | **`₹727`** (`~₹710–₹745`) | **`₹8,724`** |
| **Logs & Monitoring** | Platform stdout JSON + `/api/v1/ready` + `/api/v1/metrics` | `$0.00` | `₹0` | `₹0` | **`₹0`** | `₹0` |
| **Domain Name (Optional)** | Free `*.pages.dev` + subdomain / DuckDNS during private staging; optional `.in`/`.dev` domain later | `$0` (staging) *(optional `₹500–₹1,200/yr`)* | `₹0` | `₹0` | **`₹0`** *(or ~₹85/mo amortized)* | `₹0` *(~₹1,000/yr optional)* |
| **TOTAL INFRASTRUCTURE** | — | **`€5.99`** | **`₹603`** | **`~₹124`** | **`~₹727 / month`** | **`~₹8,724 / year`** |

> [!NOTE]
> Even adding an optional `₹1,000/year` custom domain (`~₹85/mo` amortized), total infrastructure cost stays **`~₹812/month`** — comfortably under the **₹1,000/month** budget!

---

## 2. Three Workload Scenarios (Separated from AI Inference Costs)

### Scenario 1 — Development Only (1 Developer, Minimal Usage, `<100` Docs, `<100 MB`)
- **Option A (Oracle Free ARM if capacity succeeds):** **₹0 / month** (`₹0/yr`) — `100%` dependent on Oracle Always Free capacity + Supabase/R2/Auth0 free tiers.
- **Option B (Hetzner `CX23` + Managed Free Tiers):** **~₹727 / month** (`~₹8,724/yr`). Zero sleep, full ClamAV quarantine active 24/7, automated nightly R2 backups.
- **Cost Uncertainty:** Low (`€5.99` monthly cap on Hetzner prevents runaway bills unless outbound bandwidth exceeds Hetzner's `20 TB` EU traffic cap).

### Scenario 2 — Private Beta (2–5 Users, 1–3 Projects, `100–500` Docs / `~1–3 GB` R2, `<300 MB` DB)
- **Option B (`CX23` + Supabase Free + R2 Free + Auth0 Free):**
  - Storage (`~3 GB <= 10 GB`), Class A ops (`~2k <= 1M`), Class B ops (`~20k <= 10M`), Auth0 MAU (`5 <= 25,000`), DB size (`~150 MB <= 500 MB`) **ALL remain within free allowances!**
  - **Estimated Monthly Infra Cost:** **~₹727 – ₹815 / month** (`~₹8,724 – ₹9,780 / year`, incl. optional custom domain + IGST/forex).
  - **Main Risk Driver:** Supabase Free `500 MB` database limit if storing large extracted document full-text blobs (`document_versions.extracted_text` / `source_records.content`), or Hetzner EU->India latency (`~150ms`) feeling sluggish during multi-step requests.

### Scenario 3 — Early Public Beta (10–25 Users, `2,000+` Docs / `15 GB` R2, `>500 MB` DB)
- Free tiers cross key thresholds here:
  - **Supabase:** Exceeding `500 MB` DB or requiring PITR/no-pause pushes DB to **Supabase Pro (`$25/mo` ≈ `₹2,813/mo` incl. GST/forex)** (or switching DB to **Neon Launch pay-as-you-go** at `$0.106/CU-hr` + `$0.35/GB-mo` ≈ `$5–$12/mo` ≈ `₹560–₹1,350/mo` if worker polling is tuned cleanly!).
  - **R2 Overage (beyond 10 GB):** Next `5 GB` @ `$0.0185/GB` = `$0.09/mo` (`~₹10/mo`).
  - **Compute (`4 GB` Hetzner `CX23` or DigitalOcean Bangalore `4 GB`):** `₹727/mo` (EU `CX23`) or **`$24/mo` (`~₹2,700/mo` incl. GST)** for Indian region.
  - **Estimated Monthly Infra Cost:** **~₹1,350 – ₹5,550 / month** (`₹16,200 – ₹66,600/yr`) depending on Neon Launch vs Supabase Pro and EU vs Bangalore compute. **Exceeds the initial ₹1,000 staging ceiling once public beta scale begins.**

---

## 3. Separate AI Inference Cost Model (Explicitly Isolated from Hosting)

INHERIT keeps AI inference completely decoupled behind [factory.py](file:///D:/Projects/INHERIT/backend/app/ai/providers/factory.py) and tracks per-org token budgets via `AI_DAILY_TOKEN_LIMIT_PER_ORG`:

| AI Mode / Tier | Cost (INR) | Terms & Legal Status (2026-12-09) | Recommendation |
| --- | --- | --- | --- |
| **`MockAIProvider` (`ALLOW_STAGING_MOCK_AI=true`)** | **₹0 / month** | Deterministic zero-cost testing of UI, provenance validation, quarantine blocks, and handover flows | **Use during initial staging & infra validation** |
| **BharatCode Free / Student** | **₹0 / month** (`10M tokens/day` IST for eligible students) | **NO ZDR** guaranteed on non-Pro tiers; intended for individual coding access; **not cleared for third-party customer documents** | **Local developer synthetic tests ONLY (`ALLOW_DEV_AI_PROVIDER`)** |
| **BharatCode Lite** | **₹399/mo** (`₹299/mo` student) | Shared capacity queue; ZDR only documented on Pro tier; commercial multi-tenant SaaS redistribution rights unconfirmed | **Unapproved for customer data** |
| **BharatCode Pro** | **₹999/mo** | Official site states **Zero Data Retention (ZDR)** on Pro API requests (`bharatcode.ai`); however routes via external inference partners and lacks explicit commercial SaaS multi-tenant DPA confirmation | **Pending written commercial multi-tenant SaaS / DPA confirmation (Gate G6)** |
| **Alternative Commercial Token API (e.g. OpenAI / Gemini API pay-as-you-go)** | **Unknown exact workload cost until prompt traffic measured** (typically `₹50–₹400/mo` for 5-user low-volume beta) | Pay-per-token APIs explicitly support server-side commercial SaaS backends and published API ZDR/DPA terms | **Evaluate if BharatCode declines multi-tenant SaaS DPA** |

---

## 4. What Would Cause the Budget to Exceed ₹1,000 / Month?

1. **Provisioning PaaS 2–4 GB Containers for ClamAV** (`Render Standard $25/mo` or `Railway 24/7 2 GB ~$20/mo` = `₹2,200–₹2,750/mo`).
2. **Picking Singapore/Mumbai 4 GB VPS tiers prematurely** (`DO Bangalore / Lightsail Mumbai $24/mo` = `₹2,700/mo`).
3. **Exceeding Supabase Free `500 MB` DB storage** (`Pro $25/mo` jump) — keep extracted binary files in R2, enforce `AIUsageRecord` / `AuditLog` pruning or retention policies in staging, and monitor DB size!
4. **Adding `BharatCode Pro` (`₹999/mo`) on top of `CX23` (`₹727/mo`)** -> combined `₹1,726/mo`. Keep `ALLOW_STAGING_MOCK_AI=true` (`₹0`) during infra staging!
