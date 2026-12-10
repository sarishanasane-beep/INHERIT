# INHERIT — Low-Budget Staging Operational Runbook (Prompt 12.1)

> [!WARNING]
> **Superseded in Prompt 12.2 (2026-12-10) — Historical Draft Preserved Below:** Several env names (`ENVIRONMENT`, `OIDC_*`) and the `uvicorn` module target in this 12.1 draft did not match `config.py` / `Dockerfile.backend`. Use the remediated, verified runbook at [FINAL_STAGING_RUNBOOK_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_RUNBOOK_PROMPT_12_2.md) and [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md).

**Document Status:** Planning & Verification Template Only — **NOT EXECUTED**  
**Target Topology:** Option B2 (`Hetzner CX23` 4 GB EU + Primary IPv4, `Supabase Free` `ap-south-1`, `Cloudflare R2`, `Cloudflare Pages`, `Auth0 Free`) or Option B3 (`Hetzner CX33` 8 GB EU fallback)  
**Cost Classification:** Option B2 `~₹790/mo` (Calculated from official specifications + estimated 18% IGST / ~2.5% forex); Option B3 `~₹1,156/mo`  
**Security Rule:** Replace every `<PLACEHOLDER>` at provisioning time only. Never commit `.env` files, private keys, or real tokens into Git.

> [!IMPORTANT]
> **Evidence & Execution Boundary:** No Hetzner server, Supabase database, or Cloudflare R2 bucket has been provisioned or tested live. Every command below is **Not tested — external provisioning required** against the real target host, verified statically against INHERIT's existing `docker-compose.yml`, `backend/app/core/config.py`, `backend/app/db/session.py`, `backend/app/integrations/storage.py`, and `backend/app/security/uploads.py`.

---

## 1. Initial Host Provisioning & Ubuntu 24.04 Bootstrapping

When provisioning the host manually in the cloud console:
- **Image:** Ubuntu `24.04 LTS` (minimal).
- **Authentication:** Ed25519 SSH key only (disable password SSH authentication).
- **Network:** Enable Primary IPv4 (`+€0.50/mo`) + IPv6 (`€0.00`) so Docker containers without IPv6 routing can reach GitHub Container Registry, Supabase Supavisor IPv4 pooler, Cloudflare R2, and Auth0 JWKS endpoints reliably.

First SSH boot hardening (`<SERVER_IP>`):

```bash
ssh root@<SERVER_IP>

# Create non-root sudo operator
adduser --disabled-password --gecos "" inheritops
usermod -aG sudo inheritops
mkdir -p /home/inheritops/.ssh
cp /root/.ssh/authorized_keys /home/inheritops/.ssh/
chown -R inheritops:inheritops /home/inheritops/.ssh
chmod 700 /home/inheritops/.ssh
chmod 600 /home/inheritops/.ssh/authorized_keys

# Harden SSH daemon (key-only auth, disable root SSH login)
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl restart ssh
```

---

## 2. Emergency 2 GB Swapfile Configuration

Because `4 GB` RAM leaves narrow margin during `freshclam` signature updates on `CX23`, configure a dedicated `2 GB` swapfile (`swappiness=10`) so brief memory spikes degrade gracefully instead of triggering immediate `SIGKILL` via Linux OOM-killer:

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Prefer keeping active working pages in RAM until pressure is real
sudo sysctl vm.swappiness=10
sudo sysctl vm.vfs_cache_pressure=50
printf "vm.swappiness=10\nvm.vfs_cache_pressure=50\n" | sudo tee /etc/sysctl.d/99-inherit-memory.conf
free -h
```

---

## 3. UFW Firewall & Host Surface Hardening

Expose **only** `22/tcp` (SSH — ideally restricted to your VPN/home IP CIDR), `80/tcp` (ACME HTTP-01 redirect), and `443/tcp` (Caddy TLS). Never expose `3310` (ClamAV), `5432` (PostgreSQL), `8000` (FastAPI backend), or `8080` publicly.

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable
sudo ufw status verbose
```

Enable automatic security updates:

```bash
sudo apt-get update && sudo apt-get install -y unattended-upgrades fail2ban age rclone postgresql-client-16
sudo dpkg-reconfigure -plow unattended-upgrades
```

---

## 4. Docker Engine & Docker Compose Plugin Installation

Install official Docker Engine packages on Ubuntu 24.04:

```bash
sudo apt-get update && sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker inheritops
```

---

## 5. Caddy Reverse Proxy & Automatic HTTPS

Install Caddy natively on the host (lowest overhead: ~15–25 MB RAM) or run it inside Compose forwarding to `127.0.0.1:8000`:

```caddyfile
# /etc/caddy/Caddyfile
api-staging.<YOUR_DOMAIN> {
    encode zstd gzip

    request_body {
        max_size 15MB
    }

    # Block unauthenticated public scrapes if /metrics lacks token header at edge too (defense-in-depth; backend also enforces METRICS_AUTH_TOKEN)
    reverse_proxy 127.0.0.1:8000 {
        header_up X-Real-IP {remote_host}
    }
}
```

Reload and verify TLS certificate issuance:

```bash
sudo systemctl enable --now caddy
sudo systemctl reload caddy
```

---

## 6. Staging Compose Override & Memory Limits (`CX23` Profile)

Keep `docker-compose.yml` untouched for local dev and deploy with an environment-specific override `/opt/inherit/docker-compose.staging.yml` that enforces `ConcurrentDatabaseReload no`, `MaxThreads 2`, single-process `uvicorn`, and conservative SQLAlchemy pooling (`DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=4`):

```yaml
# /opt/inherit/docker-compose.staging.yml (host-local, outside Git if host-specific)
services:
  postgres:
    profiles: ["local-only-disabled"] # Staging uses Supabase Managed PG 16, NOT local container

  clamav:
    image: clamav/clamav:1.4
    restart: unless-stopped
    environment:
      CLAMD_CONF_ConcurrentDatabaseReload: "no"
      CLAMD_CONF_MaxThreads: "2"
      CLAMD_CONF_StreamMaxLength: "15M"
      CLAMD_CONF_MaxScanSize: "25M"
      FRESHCLAM_CONF_Checks: "4"
    mem_limit: 2100m
    mem_reservation: 1400m
    volumes:
      - clamav_db:/var/lib/clamav

  backend:
    ports:
      - "127.0.0.1:8000:8000"
    command: ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
    mem_limit: 450m
    restart: unless-stopped

  worker:
    mem_limit: 400m
    restart: unless-stopped
```

> [!WARNING]
> **ClamAV Container Env Check (Target-Host Verification Required):** Verify whether the pinned `clamav/clamav:1.4` entrypoint translates `CLAMD_CONF_*` variables or requires mounting an explicit `/etc/clamav/clamd.conf` file via `volumes: - ./clamd.staging.conf:/etc/clamav/clamd.conf:ro`. Always verify active `ConcurrentDatabaseReload` and `MaxThreads` inside the container via `docker exec <clamav> grep -E 'ConcurrentDatabaseReload|MaxThreads' /etc/clamav/clamd.conf` during the target-host test!

---

## 7. Staging Environment Configuration (`.env.staging` — `chmod 600`)

Store secrets only on `/opt/inherit/.env.staging` (`chmod 600`, `chown inheritops:inheritops`), never inside the Git repository:

```dotenv
ENVIRONMENT=staging
LOG_LEVEL=INFO

# Supabase Supavisor Session Mode (IPv4-reachable port 5432, custom role syntax <role>.<project_ref>)
DATABASE_URL=postgresql+psycopg://<INHERIT_APP_USER>.<SUPABASE_PROJECT_REF>:<DB_APP_PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require
INHERIT_REQUIRE_PG_RLS=1
DB_POOL_SIZE=4
DB_MAX_OVERFLOW=4
DB_POOL_TIMEOUT_SECONDS=30
DB_STATEMENT_TIMEOUT_MS=15000

# OIDC Authentication (Auth0 Free Tenant)
AUTH_MODE=oidc
OIDC_ISSUER=https://<YOUR_AUTH0_DOMAIN>/
OIDC_AUDIENCE=<YOUR_API_AUDIENCE>
OIDC_JWKS_URL=https://<YOUR_AUTH0_DOMAIN>/.well-known/jwks.json
OIDC_CLIENT_ID=<YOUR_SPA_CLIENT_ID>

# Cloudflare R2 Object Storage (S3_KMS_KEY_ID must stay empty — R2 uses automatic AES-256-GCM)
STORAGE_BACKEND=s3
S3_BUCKET=<INHERIT_STAGING_BUCKET>
S3_REGION=auto
S3_ENDPOINT_URL=https://<CLOUDFLARE_ACCOUNT_ID>.r2.cloudflarestorage.com
S3_ACCESS_KEY_ID=<R2_BUCKET_SCOPED_ACCESS_KEY>
S3_SECRET_ACCESS_KEY=<R2_BUCKET_SCOPED_SECRET_KEY>
S3_KMS_KEY_ID=
S3_SIGNED_URL_EXPIRY_SECONDS=120

# Malware Scanning (Fail-closed ClamAV)
MALWARE_SCANNER_MODE=clamav
CLAMAV_HOST=clamav
CLAMAV_PORT=3310
CLAMAV_TIMEOUT_SECONDS=10.0
MAX_UPLOAD_BYTES=10485760

# Observability & Rate Limiting
METRICS_AUTH_TOKEN=<RANDOM_48_BYTE_TOKEN>
CORS_ORIGINS=["https://<YOUR_PAGES_SUBDOMAIN>.pages.dev"]

# AI Provider (Disabled or Mock until BharatCode DPA / Commercial review concludes)
AI_PROVIDER=mock
```

---

## 8. Supabase Supavisor Session Mode & Alembic Migration Execution

1. Connect once via Supabase SQL Editor (admin context only for role DDL):
   - Create restricted `inherit_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`) and `inherit_migrator` roles as specified in `docs/deployment/MANAGED_POSTGRESQL_SETUP.md`.
   - Grant `USAGE` on `public` and CRUD privileges to `inherit_app`.
2. Run migrations **from the host using `inherit_migrator.<project_ref>`** over Supavisor Session Mode (`port 5432`), never with the permanent runtime `inherit_app` role unless migration privileges are scoped separately:

```bash
cd /opt/inherit
DATABASE_URL="postgresql+psycopg://inherit_migrator.<SUPABASE_PROJECT_REF>:<MIGRATOR_PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require" \
  docker compose -f docker-compose.yml -f docker-compose.staging.yml run --rm --no-deps backend \
  alembic -c alembic.ini upgrade head
```

3. Verify applied revision (`20261209_0005` expected) and confirm `rolsuper = false` and `rolbypassrls = false` for `inherit_app`:

```bash
psql "postgresql://inherit_app.<SUPABASE_PROJECT_REF>:<DB_APP_PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require" \
  -c "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;"
```

---

## 9. Starting Services & Verifying Health / Metrics Gates

```bash
cd /opt/inherit
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml --profile security up -d backend worker clamav

# 1. Verify container health and ClamAV daemon readiness
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml ps
docker exec $(docker compose ps -q clamav) clamdscan --version

# 2. Verify backend health & DB readiness
curl -fsS https://api-staging.<YOUR_DOMAIN>/api/v1/health
curl -fsS https://api-staging.<YOUR_DOMAIN>/api/v1/ready

# 3. Verify /metrics fails closed without token (expect 401 or 403) and succeeds with token
curl -s -o /dev/null -w "%{http_code}\n" https://api-staging.<YOUR_DOMAIN>/metrics
curl -fsS -H "Authorization: Bearer <METRICS_AUTH_TOKEN>" https://api-staging.<YOUR_DOMAIN>/metrics | head -n 20
```

---

## 10. Mandatory Target-Host ClamAV & Memory Stress Test (Gate Before User Invites)

Before inviting external test users on `CX23` (`4 GB` RAM), execute this deterministic stress test and record actual measured numbers:

```bash
# Terminal 1: Sample host & container memory every 2 seconds into /tmp/mem_profile.log
while true; do
  printf "%s | " "$(date -Iseconds)"
  free -m | awk '/Mem:/ {printf "host_used=%sMB host_avail=%sMB | ", $3, $7} /Swap:/ {printf "swap_used=%sMB | ", $3}'
  docker stats --no-stream --format "{{.Name}}={{.MemUsage}}" | tr '\n' ' '
  echo ""
  sleep 2
done | tee /tmp/mem_profile.log
```

```bash
# Terminal 2:
# A) Confirm clamd config values active inside container
docker exec <CLAMAV_CONTAINER> grep -E 'ConcurrentDatabaseReload|MaxThreads' /etc/clamav/clamd.conf

# B) Force freshclam reload & check RSS spike + scan latency
docker exec <CLAMAV_CONTAINER> freshclam

# C) Send standard EICAR test string through backend upload flow (expect quarantined/rejected, never clean)
# Standard harmless EICAR test signature:
printf 'X5O!P%%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*' > /tmp/eicar.txt
# Upload via authenticated API test user -> verify HTTP 422/400 rejection and DB quarantine state

# D) Upload 2x 10 MB benign PDFs concurrently while triggering freshclam reload; verify zero kernel OOM kills:
dmesg -T | grep -iE 'oom|killed process' || echo "No OOM kills recorded"
```

**Pass Criteria for Staying on `CX23` (4 GB):**
- Total host RAM peak (`host_used` during reload + concurrent upload) remains `<= 3,400 MiB` (`< 85%` of `4 GB`).
- Swap usage stays `<= 256 MiB` under normal steady state.
- `dmesg` shows `0` OOM-killer events.
- `clamd` socket scan completes within `CLAMAV_TIMEOUT_SECONDS=10.0`.
- **If any criterion fails:** Immediately snapshot/upgrade host to **`CX33` (`8 GB`, `~₹1,156/mo`)** before opening staging to testers.

---

## 11. Daily Encrypted Backup & Append-Only R2 Replication (`03:00 IST`)

Because Supabase Free has no PITR and Cloudflare R2 has no native S3 bucket versioning:

1. Generate an offline `age` keypair (`age-keygen -o /opt/inherit/age-backup.key`); store the public key on the server (`/opt/inherit/backup.pub`) and keep the private decryption key **offline outside the server and outside R2**.
2. Schedule a daily off-peak cron at `21:30 UTC` (`03:00 IST`) running `/opt/inherit/scripts/backup_staging.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORK_DIR="/tmp/inherit_backup_${STAMP}"
mkdir -p "${WORK_DIR}"
trap 'rm -rf "${WORK_DIR}"' EXIT

# 1. Logical PostgreSQL dump via Supavisor Session Mode (read-only/backup role)
pg_dump "postgresql://inherit_backup.<SUPABASE_PROJECT_REF>:<BACKUP_PW>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require" \
  --format=custom --no-owner --no-privileges -f "${WORK_DIR}/inherit_${STAMP}.dump"

# 2. Encrypt locally before leaving host
age -R /opt/inherit/backup.pub -o "${WORK_DIR}/inherit_${STAMP}.dump.age" "${WORK_DIR}/inherit_${STAMP}.dump"
rm -f "${WORK_DIR}/inherit_${STAMP}.dump"

# 3. Upload encrypted DB dump to dedicated backup bucket
rclone copyto "${WORK_DIR}/inherit_${STAMP}.dump.age" "r2_backups:inherit-staging-backups/db/inherit_${STAMP}.dump.age"

# 4. Append-only mirror of live documents bucket (NEVER use rclone sync or --delete, preserving deleted files against accidental app delete!)
rclone copy "r2_live:<INHERIT_STAGING_BUCKET>/" "r2_backups:inherit-staging-backups/objects/" --ignore-existing
```

3. **Weekly Recovery Verification Drill (Mandatory before beta):**
   - Pull latest `db/*.dump.age`, decrypt locally with offline `age` private key, restore into a temporary disposable PostgreSQL 16 database, run row-count + `alembic current` + RLS `NOBYPASSRLS` sanity query, and confirm `r2_backups/.../objects/` still retains a deliberately deleted test document.

---

## 12. Logs, Monitoring, OOM Recovery & Clean Teardown

### Log Inspection

```bash
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml logs --tail=150 -f backend worker clamav
sudo journalctl -u caddy --since "1 hour ago"
```

### Lightweight Memory Check & OOM Diagnosis

```bash
free -h
docker stats --no-stream
sudo dmesg -T | grep -i -E "out of memory|killed process"
```

If OOM occurred on `CX23`:
1. Check whether `clamav` restarted (`ConcurrentDatabaseReload` leaked >1 GB during reload) -> confirm `ConcurrentDatabaseReload no`.
2. Verify `backend` uses `--workers 1` and `DB_POOL_SIZE=4`.
3. If load genuinely exceeds `4 GB`, stop staging, snapshot or rebuild onto `CX33` (`8 GB` RAM).

### Clean Teardown (End of Staging Evaluation — Stop Billing)

```bash
# 1. Drain and stop application containers
cd /opt/inherit
docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml down

# 2. Export final backup before deleting cloud resources
/opt/inherit/scripts/backup_staging.sh

# 3. Delete Hetzner VM + release Primary IPv4 in console to bring Hetzner billing to €0.00
# 4. Empty or delete temporary R2 buckets and pause/delete Supabase staging project if unneeded
```
