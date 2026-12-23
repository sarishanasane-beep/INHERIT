# INHERIT — Part 20.7: CI & Repository Security Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`

## 1. GitHub Actions Workflow Definition (`.github/workflows/ci.yml`)
- **`backend-and-rls` (`ubuntu-24.04`, Python `3.12`, PostgreSQL `16`):** Sets `INHERIT_REQUIRE_PG_RLS: "1"`, runs `alembic upgrade head`, idempotent seed, ClamAV POSIX signal tests, full pytest suite (fails if live PG RLS test skips), and Phase 0 spike.
- **`frontend` (`ubuntu-latest`, Node `22`):** Runs `npm ci`, `npm test`, `npm run build` (which executes `tsc -b && vite build`).
- **`playwright-e2e` (`ubuntu-24.04`, `needs: [backend-and-rls, frontend]`):** Runs `npx playwright test --reporter=list`.
- **Current remote CI run status:** **`NOT_VERIFIED_IN_THIS_ENV`** (`gh` CLI unavailable; additionally, Parts 20.1–20.7 are unpushed so remote CI has NOT run on them yet).

## 2. Repository Security & Secret Hygiene
| Check | Result |
|---|---|
| `.gitignore` excludes `.env`, `*.pem`, `*.key`, `*.db`, `*.sqlite*`, `*credentials*.json`, `*secret*.json`, `local_storage/` | **PASS** |
| Tracked `.env` / DB / key files (`git ls-files`) | **PASS** — only `.env.example` and `frontend/.env.example` tracked |
| Secret scan across `git diff` | **PASS** — `0` hits |
| `git diff --check` | **PASS** — exit `0` |
| Frontend `npm audit` | **PASS** — `0` vulnerabilities |
| GitHub secret-scanning / branch-protection / workflow permissions | **`NOT_VERIFIED_IN_THIS_ENV`** (`gh` CLI unavailable) |

## 3. Approvals Required Before Next Steps
1. Authorize staging, committing, and pushing Parts 20.1–20.6 (and optionally README updates).
2. Confirm remote GitHub Actions CI passes on the pushed commit.
3. Review GitHub repository security settings (visibility, secret scanning, branch protection) directly in GitHub UI or after installing `gh`.
