# INHERIT — Final Low-Budget Staging Operational Runbook (Prompt 12.2)

**Status:** Execution-Ready Template (**NOT EXECUTED** — zero accounts/VMs created)  
**Target Stack:** Hetzner `CX23` (`4 GB`) or `CX33` (`8 GB`) + Ubuntu `24.04` + [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml) + [infra/clamav/](file:///D:/Projects/INHERIT/infra/clamav/clamd.conf) + Caddy TLS + Supabase Supavisor Session Mode (`port 5432`) + Cloudflare R2/Backblaze B2  
**Security Rule:** Replace every `<PLACEHOLDER>` only on the server (`/opt/inherit/.env.staging`, `chmod 600`). Never commit real secrets.

---

## 1. Host Setup, Non-Root Operator & `2 GB` Emergency Swapfile

```bash
ssh root@<SERVER_IP>

adduser --disabled-password --gecos "" inheritops
usermod -aG sudo inheritops
mkdir -p /home/inheritops/.ssh && cp /root/.ssh/authorized_keys /home/inheritops/.ssh/
chown -R inheritops:inheritops /home/inheritops/.ssh && chmod 700 /home/inheritops/.ssh && chmod 600 /home/inheritops/.ssh/authorized_keys

sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl restart ssh

# Emergency 2 GB swapfile (NOT usable RAM; prevents abrupt OOM kills on minor spikes)
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
printf "vm.swappiness=10\nvm.vfs_cache_pressure=50\n" | sudo tee /etc/sysctl.d/99-inherit-memory.conf
sudo sysctl --system
```

## 2. Firewall, Unattended Upgrades, Docker & Caddy TLS

```bash
sudo ufw default deny incoming && sudo ufw default allow outgoing
sudo ufw allow 22/tcp && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
sudo ufw --force enable

sudo apt-get update && sudo apt-get install -y unattended-upgrades fail2ban age rclone postgresql-client-16 caddy docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker inheritops
sudo dpkg-reconfigure -plow unattended-upgrades

# Deploy checked-in Caddyfile (replace <STAGING_API_DOMAIN> only)
sudo cp /opt/inherit/infra/caddy/Caddyfile.staging /etc/caddy/Caddyfile
sudo sed -i 's/<STAGING_API_DOMAIN>/api-staging.<YOUR_DOMAIN>/g' /etc/caddy/Caddyfile
sudo systemctl enable --now caddy && sudo systemctl reload caddy
```

## 3. Supabase Supavisor Session Mode Roles & Migrations

In Supabase SQL Editor (admin):
1. Create `inherit_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`) and `inherit_migrator` + `inherit_backup` (read-only backup role).
2. Always format Supavisor usernames as **`<role>.<SUPABASE_PROJECT_REF>`** over **port `5432` (Session Mode, IPv4-reachable)**.

Run Alembic migrations via `inherit_migrator.<SUPABASE_PROJECT_REF>`:

```bash
cd /opt/inherit
DATABASE_URL="postgresql+psycopg://inherit_migrator.<SUPABASE_PROJECT_REF>:<MIGRATOR_PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require" \
  docker compose -f docker-compose.staging.yml run --rm --no-deps backend \
  alembic -c alembic.ini upgrade head

# Confirm restricted app role (must print rolsuper = f, rolbypassrls = f)
psql "postgresql://inherit_app.<SUPABASE_PROJECT_REF>:<APP_PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require" \
  -c "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;"
```

## 4. Exact Checked-In Staging Env File (`/opt/inherit/.env.staging`, `chmod 600`)

Matches [backend/app/core/config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py) field names cleanly:

```dotenv
INHERIT_ENV=staging
INHERIT_LOG_LEVEL=INFO
INHERIT_CORS_ORIGINS=https://<YOUR_PAGES_SUBDOMAIN>.pages.dev

DATABASE_URL=postgresql+psycopg://inherit_app.<SUPABASE_PROJECT_REF>:<APP_PASSWORD>@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require
INHERIT_REQUIRE_PG_RLS=1
DB_POOL_SIZE=3
DB_MAX_OVERFLOW=2
WORKER_DB_POOL_SIZE=1
WORKER_DB_MAX_OVERFLOW=1
DB_POOL_TIMEOUT_SECONDS=30
DB_STATEMENT_TIMEOUT_MS=15000
WORKER_POLL_INTERVAL_SECONDS=10.0

AUTH_PROVIDER_MODE=oidc_jwks
AUTH_ISSUER=https://<YOUR_AUTH0_DOMAIN>/
AUTH_AUDIENCE=<YOUR_AUTH0_API_AUDIENCE>
AUTH_JWKS_URL=https://<YOUR_AUTH0_DOMAIN>/.well-known/jwks.json

STORAGE_BACKEND=s3
MAX_UPLOAD_BYTES=10485760
S3_BUCKET=<INHERIT_STAGING_DOCS_BUCKET>
S3_REGION=auto
S3_ENDPOINT_URL=https://<CLOUDFLARE_ACCOUNT_ID>.r2.cloudflarestorage.com
S3_ACCESS_KEY_ID=<R2_DOCS_RW_ACCESS_KEY>
S3_SECRET_ACCESS_KEY=<R2_DOCS_RW_SECRET_KEY>
S3_KMS_KEY_ID=
S3_SIGNED_URL_EXPIRY_SECONDS=120

MALWARE_SCANNER_MODE=clamav
CLAMAV_HOST=clamav
CLAMAV_PORT=3310
CLAMAV_TIMEOUT_SECONDS=10.0
CLAMAV_MAX_CONCURRENT_SCANS=2
CLAMAV_QUEUE_WAIT_SECONDS=2.0

AI_PROVIDER_MODE=mock
ALLOW_STAGING_MOCK_AI=true

METRICS_AUTH_TOKEN=<RANDOM_48_BYTE_TOKEN>
METRICS_OPERATOR_SUBJECTS=
```

## 5. Start Services & Verify Health / Protected Endpoints

```bash
cd /opt/inherit
docker compose --env-file /opt/inherit/.env.staging -f docker-compose.staging.yml up -d --build
docker compose -f docker-compose.staging.yml ps

# Verify active ClamAV settings inside container
docker exec $(docker compose -f docker-compose.staging.yml ps -q clamav) grep -E 'ConcurrentDatabaseReload|MaxThreads|MaxQueue|StreamMaxLength' /etc/clamav/clamd.conf

curl -fsS https://api-staging.<YOUR_DOMAIN>/api/v1/health
curl -fsS https://api-staging.<YOUR_DOMAIN>/api/v1/ready
curl -s -o /dev/null -w "%{http_code}\n" https://api-staging.<YOUR_DOMAIN>/metrics   # expect 401
curl -fsS -H "X-Metrics-Token: <METRICS_AUTH_TOKEN>" https://api-staging.<YOUR_DOMAIN>/api/v1/metrics | head -n 20
```

## 6. Mandatory Target-Host ClamAV & Memory Benchmark Gate (Required Before Tester Access)

Record 10 measurements during cold startup, warm idle, single scan, 2 concurrent scans, EICAR fail-closed upload, forced `freshclam` reload (`docker exec ... freshclam`), and `pg_dump` overlap:

```bash
# Memory telemetry sampler (Terminal 1)
while true; do
  printf "%s | " "$(date -Iseconds)"
  free -m | awk '/Mem:/ {printf "host_used=%sMB host_avail=%sMB | ", $3, $7} /Swap:/ {printf "swap_used=%sMB | ", $3}'
  docker stats --no-stream --format "{{.Name}}={{.MemUsage}}" | tr '\n' ' '
  echo ""
  sleep 2
done | tee /tmp/inherit_host_benchmark.log

# Check OOM events after forced freshclam + concurrent upload stress:
sudo dmesg -T | grep -i -E 'out of memory|killed process' || echo "ZERO OOM EVENTS"
```

**Strict `CX23` Pass Threshold (`CX33` `8 GB` is Recommended Minimum Without Risk):** `host_used <= 3,200 MiB` (`>= 640 MiB` physical RAM reserve ignoring swap, with page cache & `freshclam TestDatabases yes` measured live), `0` OOM events, `0` unexpected restarts, scan latency `< 3.0s`. **If exceeded -> resize immediately to `CX33` (`8 GB`, `CLAMAV_MEM_LIMIT=3500m`).**

## 7. Automated Daily Encrypted Backups (`03:00 IST` / `21:30 UTC`) & Restore Drill

1. Generate `age` keypair (`age-keygen -o /tmp/backup.key`); copy **ONLY** public key to `/opt/inherit/backup.pub`, move `/tmp/backup.key` **strictly OFFLINE** (`password manager / encrypted USB`)!
2. Configure `/opt/inherit/scripts/staging_backup.sh` via root cron (`30 21 * * * set -a; source /opt/inherit/.env.backup; set +a; /opt/inherit/scripts/staging_backup.sh >> /var/log/inherit-backup.log 2>&1`) where `.env.backup` (`chmod 0400`) exports `PGHOST`, `PGPORT=5432`, `PGUSER`, `PGDATABASE`, and `PGPASSWORD` (no URI password on `pg_dump` argv!) and uses a separate write-only R2 token (`r2_backups`).
3. **Mandatory Restore Verification (Weekly):** Pull latest `.dump.age` + `.manifest.json`, verify `sha256sum`, decrypt offline with `age -d -i <OFFLINE_KEY>`, restore to a disposable PostgreSQL 16 DB (`pg_restore`), confirm `NOBYPASSRLS` & row counts, verify deleted R2 object still exists in `inherit-staging-backups/objects/`.

## 8. Monitoring Alerts, Incident Response & Clean Shutdown

| Metric | Alert Threshold | Immediate Operator Action |
|---|---|---|
| Host Physical RAM Used | `> 82%` (`~3,150 MiB` on CX23) | Check `docker stats`; verify `ConcurrentDatabaseReload no`; resize to `CX33` |
| Swap Usage Active | `> 256 MiB` steady | Inspect `freshclam`/scan burst; resize to `CX33` if persistent |
| NVMe Disk Used | `> 75%` (`30 GB`) | Run `docker image prune -af`, check `/var/log/journal` |
| `clamd` restarts / `malware_scan_failures_total` | `> 0` outside reload or spike `> 3/hr` | `docker compose -f docker-compose.staging.yml logs --tail=200 clamav`; fail-closed upload blocking stays automatic |
| `db_readiness_failures_total` | `>= 1` | Check Supabase project pause status & Supavisor active clients (`<= 15`) |
| Daily backup exit != `0` | Any failure (`backup_failed_*`) | Re-run `/opt/inherit/scripts/staging_backup.sh` manually and inspect `pg_dump`/`rclone` logs |

**Clean Shutdown (`€0.00` billing stop):**
`cd /opt/inherit && /opt/inherit/scripts/staging_backup.sh && docker compose -f docker-compose.staging.yml down`, then delete Hetzner VM + release Primary IPv4 in console.
