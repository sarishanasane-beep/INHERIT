# INHERIT — Controlled Staging Architecture Design

> [!IMPORTANT]
> This architecture is a **minimal single-region staging blueprint** designed to close external release gates G1–G5 without introducing Kubernetes, microservices, or unnecessary operational complexity. **No cloud resources have been provisioned or purchased.** Compare candidate hosts in [HOSTING_PROVIDER_COMPARISON.md](file:///D:/Projects/INHERIT/docs/deployment/HOSTING_PROVIDER_COMPARISON.md) and confirm current provider pricing before provisioning.

---

## 1. Architecture Diagram

```mermaid
flowchart TB
    User["Pilot User Browser (HTTPS)"] -->|"TLS 1.2+ / Static Assets"| WebHost["Frontend Container / Static CDN (Nginx SPA)"]
    User -->|"OIDC Authorization Code + PKCE"| OIDC["Managed OIDC IdP (Auth0 / Clerk / OIDC)"]
    User -->|"REST API + Bearer JWT (HTTPS)"| API["FastAPI Backend Container (Dockerfile.backend)"]

    API -->|"Fetch JWKS Public Keys"| OIDC
    API -->|"Pooled SSL + statement_timeout + RLS GUCs"| PG["Managed PostgreSQL 16 (NOSUPERUSER NOBYPASSRLS Role)"]
    API -->|"INSTREAM Scan (:3310 private network)"| AV["ClamAV Container (clamd)"]
    API -->|"Encrypted Put/Get/Delete + Presigned URL (<=120s)"| Bucket["Private S3 / R2 Bucket (SSE-KMS / AES256)"]
    API -->|"Optional: Public GitHub Only (SSRF Guarded)"| GitHub["api.github.com (Public Repos Only)"]
    API -->|"Gated by Contract & Quota"| AI["Verified External AI Provider"]

    Worker["Worker Container (python -m worker.runner)"] -->|"Per-Tenant Poll + tenant_transaction RLS"| PG
    Worker -->|"Verified Extraction Inference"| AI
    PG -.->|"WAL PITR + Encrypted pg_dump"| Backups["Isolated Backup Storage + Versioning"]
    Bucket -.->|"Bucket Versioning + Lifecycle Retention"| Backups
```

---

## 2. Minimal Staging Components & Responsibilities

| Component | Artifact / Entrypoint | Recommended Topology | Responsibility |
| --- | --- | --- | --- |
| **Frontend Hosting** | [frontend/Dockerfile](file:///D:/Projects/INHERIT/frontend/Dockerfile), [nginx.conf](file:///D:/Projects/INHERIT/frontend/nginx.conf) | Single non-root Nginx container or static CDN (`dist/`) | Serves React SPA over HTTPS with security headers, `/auth/callback` fallback, and zero secrets |
| **Backend API Container** | [Dockerfile.backend](file:///D:/Projects/INHERIT/Dockerfile.backend) (`uvicorn backend.app.main:create_app --factory`) | Single web container (`inherit`, UID `10001`) | Enforces OIDC JWT `(issuer, subject)` mapping, RBAC, malware quarantine checks, SSRF protections, rate limits, and `/metrics` |
| **Background Worker Container** | [Dockerfile.backend](file:///D:/Projects/INHERIT/Dockerfile.backend) (`python -m worker.runner`) | Dedicated co-located container sharing code & DB | Polls queued `background_jobs` per organization inside `tenant_transaction`, handles `SIGTERM` gracefully |
| **Managed PostgreSQL 16** | [MANAGED_POSTGRESQL_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/MANAGED_POSTGRESQL_SETUP.md) | Single managed PG 16 instance (`sslmode=require`) + PITR | Stores all tables (`0001`–`0005` migrations), composite FKs, and `FORCE ROW LEVEL SECURITY` |
| **Managed OIDC Identity** | [OIDC_STAGING_SETUP.md](file:///D:/Projects/INHERIT/docs/deployment/OIDC_STAGING_SETUP.md) | Hosted OIDC/JWKS tenant | Issues RS256/ES256 JWTs for SPA PKCE clients; backend verifies `iss`, `aud`, `exp`, `nbf`, `sub`, `email_verified` |
| **Private Object Storage** | [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py) (`S3ObjectStorage`) | Single private versioned S3 / R2 bucket | Stores `<organization_id>/<storage_key>` encrypted at rest (`AES256`/`aws:kms`) and issues `<= 300s` presigned URLs |
| **Malware Scanner** | [uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py) (`ClamAVMalwareScanner`) | Single private `clamav` container on internal network | Scans uploaded bytes via `INSTREAM` before storage/clean clearance; fails closed (`503`) if unavailable |
| **Redis** | *(Not provisioned in initial staging)* | Deferred until multi-replica scaling | DB-backed `background_jobs` + single-instance rate limits suffice for single-replica staging |

---

## 3. Data Flows, Trust & Tenant Isolation Boundaries

1. **Browser -> SPA & IdP (OIDC + PKCE):**
   - When `VITE_AUTH_MODE=oidc_pkce`, `LoginPage` disables dev-login completely and redirects via RFC 7636 PKCE (`S256`) + `sessionStorage` state check through `/auth/callback`.
   - Frontend bundle contains **zero** secrets or private keys.
2. **Authentication Boundary (`OIDCJwksAuthProvider` + `resolve_or_provision_user`):**
   - Verifies RS256/ES256 signature via `AUTH_JWKS_URL`, issuer, audience, `exp`, `nbf`, and `email_verified != false`.
   - Resolves `User` strictly by canonical `f"{issuer}|{sub}"` (`User.external_subject`). Email changes in the IdP update safely without cross-account takeover, and logins never grant organization ownership automatically.
3. **Database Tenant Boundary (`create_db_engine` + `FORCE ROW LEVEL SECURITY`):**
   - Runtime connects as `NOSUPERUSER NOBYPASSRLS` (`inherit_app`) with bounded `pool_size`, `connect_timeout`, and `statement_timeout`.
   - Every tenant transaction binds transaction-local GUCs (`app.current_organization_id`, `app.current_user_id`).
4. **Upload, Malware Quarantine & S3 Boundary:**
   - Upload validation verifies extension, MIME, size, and PDF/JSON signatures, then scans via `ClamAVMalwareScanner` before `S3ObjectStorage.put_bytes`.
   - Non-`clean` documents (`pending_scan`, `scanning`, `infected`, `scan_failed`) are strictly blocked from download (`403`), presigned download URL generation (`403`), and AI extraction (`409`).
5. **Startup Fail-Closed Guards ([main.py](file:///D:/Projects/INHERIT/backend/app/main.py)):**
   - Staging/production startup refuses `dev_jwt`, missing OIDC issuer/audience/JWKS, `sqlite`, `STORAGE_BACKEND=local`, empty `S3_BUCKET`, `MALWARE_SCANNER_MODE=dev_noop`, empty `CLAMAV_HOST`, or unapproved `mock` AI mode.

---

## 4. Operational Failure Modes

- **ClamAV outage in staging:** Sync uploads fail closed (`HTTP 503 malware_scanner_unavailable`) and audit logs record `document.malware_scan_failed`; zero unscanned bytes enter clean downloads or AI extraction.
- **S3 persistence rollback:** If database flush/commit fails after `S3ObjectStorage.put_bytes`, `document_service` calls `delete_bytes` immediately so orphaned objects do not accumulate.
- **JWKS / IdP outage:** `/api/v1/health` and `/api/v1/ready` stay diagnostic while protected API endpoints return `401`.
- **Single-replica limitation:** Rate limiting (`120 req/min` in staging/production) is in-memory per process; horizontally scaling `backend` requires shared Redis rate-limit counters.
