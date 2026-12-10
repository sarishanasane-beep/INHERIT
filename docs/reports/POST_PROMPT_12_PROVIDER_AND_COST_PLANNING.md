# INHERIT — Post-Prompt 12 Cloud Provider, FinOps & Staging Architecture Report

> [!NOTE]
> **Updated by Prompt 12.1 & Remediated in Prompt 12.2 (2026-12-10):** Historical Prompt 12 report preserved below. Refer to [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md) as the current authoritative staging readiness decision.

**Date:** 2026-12-09  
**Repository:** `D:\Projects\INHERIT` (`master` @ `7eef914fcd20d84c10daab3410b4b807a15e2f75`)  
**Monthly Staging Budget:** **₹0 – ₹1,000 INR / month**  
**Final Recommendation Status:** **CONDITIONALLY RECOMMENDED** *(Combination B fits ~₹727/mo incl. 18% GST & forex using free managed DB/storage/OIDC/CDN tiers plus one Hetzner `4 GB` compute host, subject to free-tier limits, Indian international card KYC, and EU compute latency).*

---

## 1. Direct Answers to the 10 Architecture & FinOps Questions

1. **Can INHERIT realistically run initial staging under ₹1,000/month?**  
   **Yes** (~₹727/month incl. 18% IGST & ~2.5% forex under Combination B), or **₹0/month** under Combination A if Oracle Cloud Always Free A1 capacity is successfully claimed.
2. **Which services can be free?**  
   Frontend static hosting (**Cloudflare Pages Free**), private S3-compatible storage (**Cloudflare R2 Free**, `<=10 GB`, card required), managed PostgreSQL 16 (**Supabase Free `ap-south-1`**, `<=500 MB`, w/ external `pg_dump` cron backup to R2), OIDC + JWKS (**Auth0 Free**, `<=25k MAU`), and `MockAIProvider` (`₹0` via `ALLOW_STAGING_MOCK_AI=true`).
3. **Which services need paid tiers?**  
   **Compute capable of running `clamd` + `freshclam` alongside FastAPI & Worker (`>=2–4 GiB` RAM)** unless Oracle Always Free A1 (`12 GB` ARM) provisions without capacity exhaustion. PaaS plans (`Render Standard 2 GB = $25/mo`, `Railway 24/7 2 GB ≈ $20/mo`) and India `4 GB` VPS hosts (`$24/mo`) exceed ₹1,000/month; **Hetzner `CX23` (`4 GB` EU @ `€5.99/mo`)** fits under ₹750/month.
4. **What is the cheapest safe combination?**  
   **Combination B:** Cloudflare Pages Free + Cloudflare R2 Free + Supabase Free (`ap-south-1`) w/ nightly encrypted `pg_dump` to R2 + Auth0 Free + Hetzner `CX23` (`4 GB` EU Docker host running Caddy + FastAPI + Worker + private `clamav` w/ `ConcurrentDatabaseReload=no`). Preserves every security control (`FORCE RLS`, `NOBYPASSRLS`, ClamAV quarantine, S3 encryption, PKCE, protected metrics).
5. **Which provider creates the most lock-in?**  
   **Supabase Free/Pro** introduces minimal lock-in if used *only* as standard PostgreSQL 16 (Alembic SQL portability remains 100%), whereas adopting Supabase Auth/Storage SDKs would increase lock-in. Keeping Auth on standard **OIDC (Auth0)** and Storage on **S3 API (Cloudflare R2)** makes migrating DB (`pg_dump`), storage (R2->S3), or IdP trivial.
6. **What would cause the monthly bill to exceed the budget?**  
   (a) Provisioning PaaS `2–4 GB` containers (`Render`/`Railway`) or Mumbai/Bangalore `4 GB` VMs (`$24/mo`), (b) Exceeding Supabase `500 MB` free DB limit (`Pro $25/mo` jump), (c) Enabling `BharatCode Pro` (`₹999/mo`) on top of `₹727/mo` infra (`₹1,726/mo`), or (d) Exceeding `10 GB` R2 / `1M` Class A writes unexpectedly.
7. **Which services should be provisioned first?**  
   (1) **Supabase Free (`ap-south-1`)**, (2) **Cloudflare Pages + R2**, (3) **Auth0 Free OIDC**, (4) **Hetzner `CX23`** Docker host.
8. **Which services can wait?**  
   Custom paid domain (`*.pages.dev` suffices initially), commercial AI inference (wait for Gate G6 written ZDR/DPA), Redis (unnecessary until `>=2` backend replicas), and India `4 GB` compute (`$24/mo`) until pilot customers pay or test latency.
9. **What are the minimum requirements before private beta?**  
   Closing Gates G3–G8: live PG 16 + R2 restore drill, live Auth0 PKCE test, live private `clamav` EICAR quarantine verification, operator-protected `/metrics`, `dev-login` confirmed `403`, and contractual AI ZDR/DPA (if external AI enabled).
10. **What changes when moving from staging to production?**  
    Move compute to Mumbai/Bangalore (`ap-south-1`), upgrade PostgreSQL to managed daily backups + PITR without 7-day auto-pause (e.g., Supabase Pro / RDS PG 16), isolate `clamav` onto dedicated high-RAM node, add Redis (`Upstash`/`managed`) if horizontally scaling backend replicas, enable AWS S3 KMS CMK / Cloudflare paid alerts, and verify legal AI DPA.

---

## 2. Limitations, Uncertainties & Supporting Docs

- **Full Comparisons:** [PROVIDER_COMPARISON_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/PROVIDER_COMPARISON_PROMPT_12.md)
- **INR Cost Scenarios:** [STAGING_COST_MODEL_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_COST_MODEL_PROMPT_12.md)
- **Architecture Blueprint:** [STAGING_ARCHITECTURE_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_ARCHITECTURE_PROMPT_12.md)
- **Provisioning Checklist:** [STAGING_PROVISIONING_READINESS_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_PROVISIONING_READINESS_PROMPT_12.md)
- **Key Uncertainties:** Exact live INR bank forex fees (`1.5%–3.5%`), Hetzner manual KYC turnaround for India accounts, real latency between EU `CX23` and Supabase Mumbai `ap-south-1`, and written BharatCode multi-tenant SaaS permission (Gate G6).
