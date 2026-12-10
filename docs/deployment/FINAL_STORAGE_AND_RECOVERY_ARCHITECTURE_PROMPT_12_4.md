# INHERIT — Final Storage & Coordinated Recovery Architecture (Prompt 12.4)

**Date:** 2026-12-10  
**Scope:** S3-compatible private object storage, Cloudflare R2 vs Backblaze B2 vs AWS S3 trade-offs, quarantine isolation, client-side encryption, and coordinated DB + object backup/restore (`RPO` / `RTO`).  
**Baseline Repository Commit:** `7eef914fcd20d84c10daab3410b4b807a15e2f75`  

---

## 1. Object Storage Provider Comparison (Staging & Growth)

| Feature / Constraint | Cloudflare R2 (`10 GB` Free Tier) | Backblaze B2 (`10 GB` Free Tier) | AWS S3 (`eu-central-1` / `ap-south-1`) |
|---|---|---|---|
| **S3v4 API Compatibility** | Yes (`Config(signature_version="s3v4")` supported) | Yes (`s3.<region>.backblazeb2.com`, `s3v4` supported) | Native standard |
| **Free Storage Allowance** | `10 GB / month` forever | `10 GB / month` forever (`$0.00695/GB/mo` above `10 GB`, based on searched B2 specs) | `5 GB` for `12 months` only |
| **Native S3 Bucket Versioning** | **Not supported natively** (Cloudflare R2 does not support S3 Bucket Versioning) | **Supported** (native Bucket Versioning included; Object Lock / Compliance immutability available at `$0` extra feature cost) | Supported (paid per-version storage & requests) |
| **Egress Cost** | `$0` egress | Free egress up to `3x` stored volume / month via Cloudflare/direct rules | High (`~$0.09–$0.109/GB`) |
| **KMS / `ServerSideEncryption` Headers** | `S3_KMS_KEY_ID=""` (default SSE only; R2 rejects custom KMS ARN without Enterprise setup) | `S3_KMS_KEY_ID=""` (SSE-B2 default; custom KMS key header not needed) | Optional AWS KMS (`SSE-KMS`) |
| **Payment Card Required?** | **Yes** (payment method required on Cloudflare account even within free tier) | Free up to `10 GB`; card required for billing above `10 GB` / Object Lock compliance upgrades | **Yes** |
| **Primary Staging Recommendation** | Suitable ONLY when paired with **`append-only` secondary replication** (`rclone copy --ignore-existing`) to mitigate lack of native versioning | **Preferred when native Object Lock / Bucket Versioning immutability is desired** on a low budget (`10 GB` free) | Deferred (cost & egress overhead) |

> **Important Security Design Choice:** INHERIT sets `S3_KMS_KEY_ID=""` by default in `.env.staging` so non-AWS S3 providers (`Cloudflare R2`, `Backblaze B2`, `MinIO`) do not reject `PutObject` requests with unsupported `aws:kms` headers.

---

## 2. Application Storage Integration & Quarantine Isolation

Implemented in [`backend/app/integrations/storage.py`](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), [`backend/app/services/document_service.py`](file:///D:/Projects/INHERIT/backend/app/services/document_service.py), [`backend/app/ai/retrieval/keyword_search.py`](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py), and [`backend/app/api/v1/workspace_routes.py`](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py):

1. **Private-Only Access:** Staging uses `STORAGE_BACKEND=s3` with private bucket ACLs (`presigned` downloads gated behind tenant membership, RBAC, and `Document.scan_status == "clean"` checks).
2. **S3 Credentials & SigV4:** `Settings` exposes `s3_access_key_id` and `s3_secret_access_key` (`backend/app/core/config.py`), passed explicitly into `boto3.client(..., config=Config(signature_version="s3v4"))` alongside IAM-role fallback when blank.
3. **Quarantine-by-Default State Machine:**
   - Unscanned or deferred uploads persist with `scan_status="pending_scan"` (`scan_checksum=None`).
   - Mid-scan worker crashes roll back inside a transaction `SAVEPOINT` (`with db.begin_nested():` in `worker/runner.py`) so partial domain mutations never stick as `"scanning"` and never falsely reach `"clean"`.
   - Failed scanner connections mark `scan_status="scan_failed"` and schedule bounded retries (`max_attempts` enforced).
   - Infected files transition to `scan_status="infected"`, record `scanned_at`, fail closed (`422` / `403`), and are deleted from the live bucket on infected upload rejection.
4. **Quarantine Exclusion Across All Retrieval Paths (Fixed in Prompt 12.4):**
   - **Document Download:** Blocked (`403`) whenever `scan_status != "clean"` or `scan_checksum != version.checksum`.
   - **Knowledge Extraction (`extract_source_knowledge`):** Blocked whenever a document-linked `ProjectSource` is not `"clean"`.
   - **Knowledge Search & AI Assistant (`search_project_knowledge`):** Outer-joins `Document` on `(organization_id, project_id, source_id)` and excludes any document-backed source whose `scan_status != "clean"` or `scan_checksum != checksum`, preventing quarantined or infected content from leaking into AI prompts or citations.

---

## 3. Ransomware-Resistant Backup & Append-Only Replication

Implemented across [`scripts/staging_backup.sh`](file:///D:/Projects/INHERIT/scripts/staging_backup.sh) and [`scripts/backup_recovery.py`](file:///D:/Projects/INHERIT/scripts/backup_recovery.py):

1. **Schedule Separation:**
   - **`03:00 IST` (`21:30 UTC`):** Daily backup (`scripts/staging_backup.sh`) runs `pg_dump --format=custom --no-owner --no-privileges`, encrypts offline with `age -R /opt/inherit/backup.pub` (only the public key exists on the staging VM; the private decryption key is kept offline by the operator), generates a SHA-256 + byte-count `.manifest.json`, uploads to `BACKUP_REMOTE_DB` (`inherit-staging-backups/db`), mirrors `LIVE_REMOTE_OBJS` -> `BACKUP_REMOTE_OBJS` using `rclone copy ... --ignore-existing`, and prunes ONLY timestamped `inherit_*.dump.age` / `inherit_*.manifest.json` older than `RETENTION_DAYS=30d`.
   - **`03:15 IST` (`21:45 UTC`):** `scripts/staging_clamav_update.sh` runs cleanly **15 minutes after** backup completion so backup RAM/disk I/O and `freshclam` signature validation never contend.
2. **Separated Credential Privilege:**
   - `r2_live`: Write/read/delete token scoped exclusively to `inherit-staging-docs` (live uploads).
   - `r2_backups` / B2 backup bucket: Write-only create/list token for `inherit-staging-backups` (or Backblaze B2 bucket with Object Lock governance/compliance enabled). Compromising the live VM cannot decrypt historical dumps (no `age` private key) and `--ignore-existing` ensures deleted live files remain recoverable in `BACKUP_REMOTE_OBJS`.
3. **Manifest & Restore Integrity (`backup_recovery.py`):**
   - Validates backup manifest schema (`db_artifact`, `raw_sha256`, `encrypted_sha256`, `raw_bytes`, `encrypted_bytes` or `object_count` for Python recovery engine), rejects path traversal (`..` / absolute paths) and oversized keys, and refuses restoration if any object or dump SHA-256 fails verification.
4. **PostgreSQL Credential Hygiene:**
   - Uses `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `PGPASSWORD`, and `PGSSLMODE=require` environment variables (`libpq`), never passing credentials in CLI `argv`.

---

## 4. Recovery Objectives (`RPO` / `RTO`) & Verification Boundary

| Metric | Target | Notes & Observed Evidence |
|---|---|---|
| **Database `RPO`** | `<= 24 hours` | Daily `03:00 IST` encrypted `pg_dump` (Supavisor Session Mode `5432`) + Supabase automated daily snapshots (if on paid Supabase; free tier lacks PITR). |
| **Object Storage `RPO`** | `<= 24 hours` | Daily `rclone copy --ignore-existing` mirror (`~3,539.54 ms` local simulation). Instant upload durability inside primary S3 bucket. |
| **Coordinated `RTO`** | `<= 60 minutes` | Fresh DB restore + Alembic verify + object mirror sync + container boot (`staging` pilot tolerance). |
| **What Was Verified Locally** | Local simulation | [`scripts/verify_local_backup_restore.py`](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py) passed end-to-end (`OpenSSL AES-256-CBC` + `PBKDF2`, manifest verification, tampered-ciphertext rejection, local append-only mirror preserving deleted objects, and restore hash parity). |
| **What Remains Unverified Externally** | Target Linux host + real cloud bucket | Live `pg_dump` / `pg_restore` against Supabase Supavisor `5432`, real `age` keypair round-trip, and `rclone` against Cloudflare R2 / Backblaze B2 buckets (tools and accounts intentionally absent/not provisioned locally). |
