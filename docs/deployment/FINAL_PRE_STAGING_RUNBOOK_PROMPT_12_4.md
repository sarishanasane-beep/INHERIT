# INHERIT — Final Pre-Staging Provisioning & Verification Runbook (Prompt 12.4)

**Status:** Pre-staging manual execution playbook (nothing has been provisioned or deployed yet).  
**Target Host OS:** Ubuntu `24.04 LTS` (`x86_64`, `Hetzner CX23` `4 GB` primary or `CX33` `8 GB` fallback).  

---

## 1. Pre-Provisioning Operator Prerequisites (External Accounts Required)

Before touching a server, the operator must manually create and obtain credentials from:
1. **Managed PostgreSQL 16 (Supabase `ap-south-1` Mumbai):**
   - Admin connection URI (`postgres` / `postgres.<ref>`) ONLY for running Alembic migrations & initial role creation — **never** stored on the app runtime.
   - Restricted runtime role (`inherit_app`) with `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`.
   - Supavisor **Session Mode (`port 5432`)** pooler URI (NOT Transaction Mode `6543`, which breaks `psycopg3` prepared statements and startup options).
2. **Private Object Storage (Backblaze B2 `10 GB` Free Tier preferred, or Cloudflare R2):**
   - Bucket 1 (`inherit-staging-docs`): Live uploads, restricted read/write/delete API key for app + worker.
   - Bucket 2 (`inherit-staging-backups`): Separate write/create-only API key (no delete permission on app host; enable Object Lock if on B2).
3. **OIDC Identity Provider (Auth0 Free / Cognito):**
   - Tenant SPA application with PKCE enabled (`code` flow, exact redirect URI for your Cloudflare Pages URL), issuer URL, audience, and client ID.
4. **Offline `age` Encryption Keypair:**
   - Generate locally on your trusted workstation: `age-keygen -o inherit-backup-private.key`.
   - Store `inherit-backup-private.key` **strictly offline** (password manager / hardware backup).
   - Copy **ONLY** the public recipient (`age1...`) to `/opt/inherit/backup.pub` on the staging server.

---

## 2. Host Provisioning & OS Hardening (`CX23` / `CX33`)

```bash
# 1. Update packages & install Docker Engine + Compose + backup utilities + ufw
sudo apt-get update && sudo apt-get upgrade -y
sudo apt-get install -y ca-certificates curl gnupg ufw docker.io docker-compose-v2 age rclone postgresql-client-16

# 2. Configure 2 GB emergency swapfile (disaster buffer ONLY — NOT routine RAM)
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-inherit-memory.conf
sudo sysctl -p /etc/sysctl.d/99-inherit-memory.conf

# 3. Restrictive firewall (SSH + HTTP/HTTPS Caddy reverse proxy only)
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable
```

---

## 3. Environment Setup & Database Migration (`Session Mode 5432`)

```bash
sudo mkdir -p /opt/inherit && sudo chmod 700 /opt/inherit
# Clone repository at verified commit SHA (after CI passes) into /opt/inherit/app
# Create /opt/inherit/.env.staging (chmod 600) with real staging secrets:
#   INHERIT_ENV=staging
#   DATABASE_URL=postgresql+psycopg://inherit_app:<PW>@<SUPAVISOR_HOST>:5432/postgres?sslmode=require
#   DB_POOL_SIZE=4
#   DB_MAX_OVERFLOW=2
#   AUTH_PROVIDER_MODE=oidc
#   OIDC_ISSUER=...
#   OIDC_AUDIENCE=...
#   STORAGE_BACKEND=s3
#   S3_ENDPOINT_URL=...
#   S3_BUCKET=inherit-staging-docs
#   S3_ACCESS_KEY_ID=...
#   S3_SECRET_ACCESS_KEY=...
#   S3_KMS_KEY_ID=
#   MALWARE_SCANNER_MODE=clamav
#   CLAMAV_HOST=clamav
#   CLAMAV_PORT=3310
#   CLAMAV_NO_FRESHCLAMD=true
#   CLAMAV_MEM_LIMIT=2048m   # CX23 Architecture C default; raise if CX33 used
#   CLAMAV_MAX_CONCURRENT_SCANS=2
#   AI_PROVIDER_MODE=mock    # Leave mock until provider DPA/commercial terms verified

# Verify restricted role + live PG RLS using temporary migration shell (do NOT persist admin URL on host)
cd /opt/inherit/app
alembic upgrade head
# Confirm rolsuper = false AND rolbypassrls = false for inherit_app in psql!
```

---

## 4. Target-Host Acceptance Benchmark & Controlled Boot (Mandatory Gate Before Inviting Users)

Run the included benchmark script cleanly before admitting external testers:

```bash
cd /opt/inherit/app
COMPOSE_FILE=docker-compose.staging.yml ENV_FILE=/opt/inherit/.env.staging \
  bash scripts/target_host_clamav_benchmark.sh
```

**Pass Criteria on `CX23` (`4 GB`):**
1. Cold boot completes; `clamav` + `backend` report `healthy` without crash loops.
2. Steady host physical RAM (`free -m`) plus peak during `2x 10 MiB` concurrent scans stays **`<= 3,150 MiB` (`<= ~80%`)**.
3. `staging_clamav_update.sh` (`stop -> freshclam TestDatabases yes -> start`) completes cleanly and restores `PING -> PONG` health check.
4. EICAR test triggers `clamdscan` detection (`non-zero` exit / upload rejected cleanly with HTTP `422` / `scan_status=infected`).
5. `dmesg -T` shows **ZERO** Linux OOM kills.

> **Escalation Rule:** If any criterion fails (`RSS > 3,150 MiB`, swap thrash, or OOM kill), immediately resize the VPS to **`Hetzner CX33` (`8 GB`)** before opening staging.

---

## 5. Automated Cron Schedules & Weekly Recovery Drill

Install root cron entries (`sudo crontab -e`) keeping `03:00 IST` backups and `03:15 IST` ClamAV updates **strictly non-overlapping**:

```cron
# Server timezone UTC: 03:00 IST = 21:30 UTC; 03:15 IST = 21:45 UTC
30 21 * * * cd /opt/inherit/app && PGHOST=<HOST> PGPORT=5432 PGUSER=<DUMP_USER> PGDATABASE=postgres PGPASSWORD='<PW>' BACKUP_PUB_KEY=/opt/inherit/backup.pub bash scripts/staging_backup.sh >> /var/log/inherit_backup.log 2>&1
45 21 * * * cd /opt/inherit/app && ENV_FILE=/opt/inherit/.env.staging COMPOSE_FILE=docker-compose.staging.yml bash scripts/staging_clamav_update.sh >> /var/log/inherit_clamav_update.log 2>&1
```

**Weekly Operator Restore Drill (Disposable Database):**
1. Download latest `inherit_*.dump.age` + `.manifest.json` from `BACKUP_REMOTE_DB`.
2. Verify SHA-256 against manifest, decrypt locally with the offline `age` private key, `pg_restore` into a disposable test database, verify row counts & sample object SHA-256 parity from `BACKUP_REMOTE_OBJS`, and immediately drop the disposable restore DB.

---

## 6. Clean Teardown Procedure

```bash
cd /opt/inherit/app
docker compose --env-file /opt/inherit/.env.staging -f docker-compose.staging.yml down --volumes --remove-orphans
# Optionally wipe /opt/inherit/.env.staging via shred -u, delete cloud buckets/DBs/VPS in provider console.
```
