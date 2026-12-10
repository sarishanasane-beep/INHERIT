# INHERIT — Manual Staging Provisioning Readiness Checklist (Prompt 12)

> [!NOTE]
> **Updated by Prompt 12.1 & Remediated in Prompt 12.2 (2026-12-10):** Historical checklist preserved below. Use [FINAL_STAGING_RUNBOOK_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_RUNBOOK_PROMPT_12_2.md) and [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md) before any provisioning.

> **STRICT NOTICE:** Zero accounts, DNS records, buckets, databases, or secrets have been created. Execute these steps **only** after user sign-off.

---

## 1. Provisioning Sequence (First -> Optional Later)

| Step | Service | Tier & Region | Required User Action | Why First / Wait? |
| --- | --- | --- | --- | --- |
| **1 (First)** | **Supabase** | Free (`ap-south-1` Mumbai) | Create project, record admin DB URI, create `inherit_migrator` & `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) via SQL Editor | Core persistent state & RLS anchor |
| **2 (First)** | **Cloudflare** (Pages + R2) | Free (`R2` requires international card KYC for activation; `$0` within 10 GB) | Activate R2, create private bucket (`inherit-staging-docs`), enable versioning & Block Public Access, generate scoped R2 S3 API token; connect Pages to SPA build | Object storage & static SPA CDN |
| **3 (First)** | **Auth0** | Free (`25k MAU`) | Create SPA application (Authorization Code + PKCE `S256`), create API identifier (`inherit-staging-api`), set `/auth/callback` URL | Real managed OIDC + JWKS verification (Gate G4) |
| **4 (First)** | **Hetzner Cloud** | `CX23` (`4 GB` RAM, EU `fsn1`/`nbg1`, `€5.99/mo` ≈ `₹727` w/ IGST) | Register (prefer non-free domain email, no VPN, pass passport/PAN/Aadhaar KYC if prompted), provision Ubuntu LTS + UFW (`22`/`80`/`443` only), install Docker, deploy Caddy + `backend` + `worker` + private `clamav` (`ConcurrentDatabaseReload=no`) | First reliable sub-₹1,000 host supporting `4 GB` ClamAV RAM + persistent worker |
| **5 (Wait / Optional)** | Custom Domain | Optional `.in`/`.dev` (`₹500–₹1,200/yr`) | Register domain & point CNAME/A records to Cloudflare (`pages.dev` works free first!) | Optional branding; can wait until pilot testing |
| **6 (Wait / Gated)** | External AI Provider | `ALLOW_STAGING_MOCK_AI=true` (`₹0`) first; commercial AI ONLY after Gate G6 ZDR/DPA | Keep `MockAIProvider` in staging while verifying infra; obtain written multi-tenant commercial ZDR/DPA before enabling real AI | Never send non-synthetic project content without contractual DPA |

---

## 2. Provider Values to Collect & Secret Storage

**Never place secrets in Git or `frontend` build variables.** Store backend secrets in Hetzner VM `.env` (permissions `0600`) or secret manager + GitHub `staging` Environment secrets:

| Provider | Public / Variable to Collect | Secret to Collect Securely |
| --- | --- | --- |
| **Supabase** | Host (`aws-0-ap-south-1.pooler.supabase.com:5432` or direct TLS), `INHERIT_CORS_ORIGINS` | `DATABASE_URL` (`inherit_app` URI w/ `sslmode=require`), `STAGING_MIGRATION_DATABASE_URL` (`inherit_migrator` URI) |
| **Cloudflare R2** | `S3_BUCKET`, `S3_ENDPOINT_URL` (`https://<ACCOUNT_ID>.r2.cloudflarestorage.com`), `S3_REGION=auto`, `S3_KMS_KEY_ID=""` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (R2 bucket-scoped R/W token), Backup encryption passphrase |
| **Auth0** | `AUTH_ISSUER`, `AUTH_AUDIENCE`, `AUTH_JWKS_URL`, `VITE_OIDC_AUTHORITY`, `VITE_OIDC_CLIENT_ID`, `VITE_AUTH_MODE=oidc_pkce` | *(None required — SPA uses PKCE without client secret)* |
| **Hetzner / Caddy** | Public staging API hostname (`VITE_API_BASE_URL`), `MALWARE_SCANNER_MODE=clamav`, `CLAMAV_HOST=clamav` | `METRICS_AUTH_TOKEN` (32+ byte random secret) + `METRICS_OPERATOR_SUBJECTS` |

---

## 3. Pre-Beta Security & Backup Check Before Allowing Real Pilot Users

1. Run `SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;` via `inherit_app` (`false / false`).
2. Verify `GET /api/v1/metrics` returns `401`/`403` without monitoring credentials.
3. Verify EICAR harmless test string upload is rejected (`422`), zero bytes saved in R2, and `AuditLog` records `document.malware_detected`.
4. Execute **Gate G3 Restore Drill** (`pg_dump` + R2 restore -> run `test_postgresql_rls.py` against disposable clone).
5. Confirm `dev-login` returns `403` and only Auth0 PKCE SSO is rendered on SPA.
