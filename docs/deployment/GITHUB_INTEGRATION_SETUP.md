# INHERIT — Public GitHub Contribution Intelligence Setup & Operational Runbook

## 1. Scope & Read-Only Public Boundary
- INHERIT connects strictly to **public** GitHub repositories via HTTPS (`https://github.com/<owner>/<repo>`).
- No personal GitHub OAuth token, GitHub App private key, or repository `git clone` binary transfer is required or permitted in this milestone.
- Repository commit messages, PR descriptions, and bounded diffs are stored as untrusted imported evidence (`origin="imported_external"`) and sanitized before AI synthesis.

## 2. Configuration Bounds (`backend/app/core/config.py`)
| Variable | Default | Purpose |
|---|---:|---|
| `GITHUB_API_BASE_URL` | `https://api.github.com` | HTTPS allowlisted REST endpoint |
| `GITHUB_SYNC_MAX_COMMITS` | `20` | Commits capped per sync job |
| `GITHUB_SYNC_MAX_PULLS` | `15` | Pull requests capped per sync job |
| `GITHUB_SYNC_MAX_FILES_PER_COMMIT` | `40` | Changed files retained per commit |
| `GITHUB_SYNC_MAX_DIFF_BYTES_PER_FILE` | `8192` | Bounded UTF-8 patch excerpt size per file |
| `GITHUB_SYNC_MAX_TOTAL_BYTES` | `512000` | Cumulative HTTP payload byte cap per sync |
| `GITHUB_SYNC_MAX_API_REQUESTS` | `45` | Outbound REST call limit per sync |
| `GITHUB_SYNC_MAX_DURATION_SECONDS` | `20.0` | Elapsed sync runtime budget |
| `AUTO_DISPATCH_GITHUB_SYNC_IN_API` | `true` | Dispatch sync inline (`false` in worker-only queues) |

## 3. Operational Runbook
1. **Sync Rate Limits (`HTTP 429` / `X-RateLimit-Remaining: 0`):** `sync_run` is recorded `failed` (`error_category="rate_limited"`), prior synced commits/links remain intact, and worker jobs move to `retry_scheduled` with exponential backoff (`worker/runner.py`).
2. **Unavailable or Turned-Private Repository (`404` / `private: true`):** Repository transitions to `connection_status="unavailable"` without erasing previously synced continuity knowledge or confirmed links.
3. **Force-Pushed Default Branch:** `PublicGitHubClient.sync_repository` sets `force_push_detected=True` when the stored `sync_cursor_sha` is absent from fetched history, recording a non-destructive warning while preserving prior verified records.
4. **Disconnecting a Repository:** `DELETE .../github/repositories/{repository_id}` marks `archived_at` and `connection_status="disconnected"`, immediately blocking future assistant retrieval and live citation provenance lookups (`403`).
