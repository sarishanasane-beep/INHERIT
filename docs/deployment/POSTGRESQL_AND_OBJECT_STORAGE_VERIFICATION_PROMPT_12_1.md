# INHERIT — Supabase PostgreSQL 16 & Cloudflare R2 Verification (Prompt 12.1)

> [!NOTE]
> **Updated in Prompt 12.2 (2026-12-10) — Historical Verification Preserved Below:** See [DATABASE_CONNECTION_AND_RLS_READINESS_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/DATABASE_CONNECTION_AND_RLS_READINESS_PROMPT_12_2.md), [OBJECT_STORAGE_BACKUP_AND_RESTORE_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/OBJECT_STORAGE_BACKUP_AND_RESTORE_PROMPT_12_2.md), and [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md) for the corrected Supavisor 15-slot connection budget (`5+2=7 <= 15`), S3v4 R2 config fixes, and executed encrypted backup/restore tests.

**Date:** 2026-12-09  
**Code Inspected:** [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py), [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py), [20261209_0005_document_scan_status.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0005_document_scan_status.py)

---

## 1. Supabase Free PostgreSQL 16 Technical Compatibility Audit

### 1.1 IPv4 vs IPv6 & Supavisor Pool Modes (Verified via Official Docs `2026-12-09`)
- **Direct Connection (`db.<project_ref>.supabase.co:5432`):**
  - Resolves to **IPv6 ONLY** unless paying `$4/month` for Supabase's IPv4 add-on!
  - Even though Hetzner Cloud provides free server IPv6, default Docker bridges disable IPv6 egress unless Docker `daemon.json` enables IPv6 NAT/routing (`"ipv6": true`).
- **Supavisor Session Mode (`aws-0-ap-south-1.pooler.supabase.com:5432`) — RECOMMENDED FOR STAGING:**
  - **IPv4-reachable for free** (works inside standard Docker containers with zero host IPv6 config!).
  - Custom role syntax: username MUST be formatted as **`<role>.<project_ref>`** (e.g., `inherit_app.<project_ref>` and `inherit_migrator.<project_ref>`).
  - Preserves persistent session context, supports SQLAlchemy `psycopg` 3 prepared statements, and supports startup connection `options=-c statement_timeout=15000` from [create_db_engine](file:///D:/Projects/INHERIT/backend/app/db/session.py).
- **Supavisor Transaction Mode (`port 6543`) — NOT RECOMMENDED WITHOUT TESTING:**
  - While INHERIT's `set_config('app.current_organization_id', ..., true)` (`is_local=true`) IS transaction-safe, `psycopg` 3 automatic server-side prepared statements and `connect_args["options"] = "-c statement_timeout=..."` in `session.py` conflict with stateless transaction multiplexing unless prepared statements are explicitly disabled and timeouts are moved exclusively to `ALTER ROLE inherit_app SET statement_timeout = '15s'`. **Stick to Session Mode (`port 5432`) with bounded pools (`DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=4`).**

### 1.2 Free-Tier Limits, Pooling Caps & Pause Behavior
- **PostgreSQL 16 + `FORCE RLS` + Custom Roles (`inherit_app` `NOSUPERUSER NOBYPASSRLS`, `inherit_migrator`):** Supported (`Supported by official docs`; requires live verification on target Supabase project SQL Editor).
- **Storage & Compute:** `500 MB` database size cap (`~500+` docs w/ metadata & extracted text easily fits `~150–300 MB` if large binaries stay in R2), unlimited active compute hours while awake.
- **Connection Limits (`Statically reviewed`):** Configure **`DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=4`** on both `backend` and `worker` (`max 16` pooled connections total <= Supabase Session Mode limits).
- **7-Day Zero-Activity Pause:** Free projects auto-pause after `7` consecutive days of **zero** traffic (`unpaused manually via dashboard, data preserved`). Normal staging testing + daily `pg_dump` backup keep it awake naturally when active; do **not** run artificial no-op pings purely to evade suspension rules.

---

## 2. Encrypted Daily PostgreSQL Backup & Restore Architecture (Zero Managed Free Backups)

Since Supabase Free omits daily backups:

```text
03:00 IST Cron -> pg_dump (inherit_migrator URI, --format=custom --no-owner --no-privileges)
              -> sha256sum > .sha256 manifest
              -> age / OpenSSL AES-256-GCM encrypt (passphrase kept ONLY off-host in password manager + host backup env, NEVER inside R2!)
              -> Upload to R2 private bucket `inherit-staging-backups` (`db/YYYY-MM-DD/inherit_pg.dump.age` + `.sha256`)
              -> Prune local tmp immediately; R2 lifecycle retains daily backups 30 days.
```

- **Key Management:** Encryption key/passphrase resides in the developer's password manager AND a restricted root-only `/etc/inherit/backup.key` (`chmod 0400`) on the server — **never stored in R2 or Git**. Even if R2 credentials leak, database dumps remain encrypted!
- **RPO / RTO:** `RPO <= 24 hours` (daily cron); `RTO <= 60 minutes` (fresh Supabase project / local Postgres restore + `alembic current` + `inherit_app` role grant verification).
- **Restore & RLS Post-Restore Drill:** Decrypt -> checksum verify -> `pg_restore` using `inherit_migrator` -> verify `SELECT relrowsecurity, relforcerowsecurity FROM pg_class` + `rolsuper=false, rolbypassrls=false` on `inherit_app` -> hit `/api/v1/ready` (`200`). *(Not yet tested against live Supabase/R2).*

---

## 3. Cloudflare R2 Compatibility & Object Recovery Audit (`2026-12-09`)

### 3.1 Official R2 Capabilities Verified
- **S3 API & `S3ObjectStorage` Compatibility (`Statically reviewed` vs `developers.cloudflare.com/r2`):**
  - Endpoint: `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` (`S3_REGION=auto`, `S3_USE_SSL=true`).
  - Core ops (`put_object`, `get_object`, `delete_object`, multipart >5 MiB, `generate_presigned_url`) **compatible without code changes** in [S3ObjectStorage](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py).
  - Encryption at rest: Automatic managed **AES-256-GCM** on R2 (`S3_KMS_KEY_ID=""` so `S3ObjectStorage` sends `"AES256"` rather than unsupported `aws:kms` CMK headers!).
  - Private bucket & URL security: No public `r2.dev` subdomain enabled; `<= 120s` presigned URLs issued only after project RBAC + `scan_status=='clean'` + `scan_checksum == checksum`; `%2e%2e`/`%2f` traversal blocked.

### 3.2 CRITICAL CORRECTION vs Prompt 12: R2 Has NO Native Bucket Versioning!

> [!CAUTION]
> **Audit Discovery:** Official Cloudflare R2 documentation confirms **Cloudflare R2 does NOT natively support S3 Bucket Versioning** (`put_object` on the same key overwrites immediately, and `delete_object` permanently removes the object with no delete marker!). Prompt 12 documentation assumed R2 Bucket Versioning worked like AWS S3.

### 3.3 Concrete Object Recovery Architecture (Compensating for Zero R2 Versioning)

1. **Overwrites Already Prevented by App Code:** Every upload creates an immutable UUID `storage_key` (`f"{uuid.uuid4()}{ext}"`) and `DocumentVersion` row ([document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py)) — v2 **never** overwrites v1's R2 object key!
2. **Deletion Protection (Secondary R2 Backup Bucket — ₹0 within 10 GB Free Pool):**
   - `delete_project_document` calls `storage.delete_bytes(...)`, which permanently deletes from the active R2 bucket (`inherit-staging-docs`).
   - Run daily `rclone copy` (never `--delete` / `sync --delete`!) from `inherit-staging-docs` -> **`inherit-staging-backups/objects/`** using a separate append-only `PutObject`-only R2 API token (shares Cloudflare's `10 GB` account free tier cleanly, `$0` extra up to 10 GB combined!). Lifecycle rule expires backup object copies after `30–60` days.
3. **Six Recovery Scenarios:**
   - **Deleted object / accidental `delete_project_document`:** Copy object key from `inherit-staging-backups/objects/<org_id>/<key>` back to `inherit-staging-docs` and restore metadata row from `pg_dump` if needed.
   - **Accidentally overwritten object:** Impossible at app layer (immutable UUID keys); R2 backup bucket copy preserves original bytes if an operator manually overwrote a key.
   - **Corrupted upload:** Rejected pre-storage by checksum/extension/PDF/JSON validation + `run_document_version_scan` SHA-256 verification before `clean` status.
   - **DB restored to an older point:** Older `DocumentVersion` UUID keys still exist untouched in R2 (or `inherit-staging-backups`); verify `sha256` checksum on download. Orphaned newer keys uploaded *after* DB snapshot remain harmlessly isolated (`no DB reference can reach them`) and can be audited via periodic reconciliation script.
   - **DB backup exists, objects missing:** Rehydrate missing `<org_id>/<storage_key>` files from `inherit-staging-backups/objects/`.
   - **Objects exist, DB metadata missing:** Restore `pg_dump` first; R2 keys are opaque UUIDs under `<org_id>/` and are unreachable without DB + RBAC authorization.
4. **Alternative if Native Versioning Needed Immediately:** Switch object storage config (`STORAGE_BACKEND=s3`, `S3_ENDPOINT_URL`) to **Backblaze B2** (`10 GB` free + native file versioning/hide markers) or **AWS S3 Mumbai** (free 12m up to `5 GB`, native S3 Versioning + Object Lock).
