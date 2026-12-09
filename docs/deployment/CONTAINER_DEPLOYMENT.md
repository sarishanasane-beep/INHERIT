# INHERIT — Containerization & Local Staging-Like Stack

## 1. Container Artifacts

- **[Dockerfile.backend](file:///D:/Projects/INHERIT/Dockerfile.backend)** — Multi-stage `python:3.12-slim` image supporting both API and worker processes:
  - Installs production packages + `[staging]` (`boto3`, `cryptography`) from [pyproject.toml](file:///D:/Projects/INHERIT/pyproject.toml), excluding `pytest` (`dev`).
  - Creates and switches to non-root user `inherit` (`UID 10001`).
  - Executes `uvicorn backend.app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers` as PID 1 so `SIGTERM` triggers clean shutdown.
  - Worker containers override `CMD` with `["python", "-m", "worker.runner"]`, which traps `SIGTERM`/`SIGINT` cleanly.
  - Defines `HEALTHCHECK` against `/api/v1/health`.
- **[frontend/Dockerfile](file:///D:/Projects/INHERIT/frontend/Dockerfile)** & **[frontend/nginx.conf](file:///D:/Projects/INHERIT/frontend/nginx.conf)**:
  - Builds the SPA in `node:22-alpine` (`npm ci && npm run build`) accepting only non-secret `VITE_*` build arguments.
  - Serves `dist/` from `nginx:1.27-alpine` running unprivileged as `USER nginx` on port `8080`.
  - Sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, and `Permissions-Policy`, caches hashed `/assets/`, and applies `try_files $uri $uri/ /index.html` (`no-store`) for `/auth/callback` and SPA routes.
- **[.dockerignore](file:///D:/Projects/INHERIT/.dockerignore)** — Excludes `.git`, `.venv`, `.env*`, `.db`/`.sqlite3`, local storage, `node_modules`, tests, and Playwright artifacts so secrets never enter container build contexts.
- **[docker-compose.yml](file:///D:/Projects/INHERIT/docker-compose.yml)** & **[infra/postgres-init/01_create_app_role.sql](file:///D:/Projects/INHERIT/infra/postgres-init/01_create_app_role.sql)**:
  - `postgres` (`postgres:16-alpine`) creates `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) automatically on fresh volume initialization.
  - `migrate` executes `alembic -c alembic.ini upgrade head` once `postgres` is healthy, before `backend` and `worker` start.
  - Optional profiles: `--profile storage` starts MinIO S3-compatible storage; `--profile security` starts `clamav/clamav:1.4`.

---

## 2. Commands for Verification Where Docker Is Installed

```powershell
# Validate Compose schema and env interpolation
docker compose config

# Build images cleanly
docker compose build

# Start core stack (Postgres 16 + Alembic migrate + FastAPI + Worker + Nginx SPA)
docker compose up -d --wait

# Optional: include local S3 (MinIO) and ClamAV sidecars
docker compose --profile storage --profile security up -d --wait
```

> [!NOTE]
> **Local Execution Status:** Docker was **not** installed on the development workstation (`DOCKER=False`), so Dockerfiles and Compose YAML were validated statically and through code/syntax review rather than live `docker build` execution on this host. Verify `docker compose build` and `docker compose up` in CI or a Docker-enabled host before staging rollout.
