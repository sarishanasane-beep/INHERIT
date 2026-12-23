# INHERIT — Part 20.7.3: GitHub Sync Persistence & Incremental Sync Verification

**Date:** 2026-12-20  
**Repository:** `sarishanasane-beep/INHERIT` (branch `master`)  
**Mode:** Strictly read-only (zero DB mutations, zero `.env` edits, zero live GitHub calls, zero Git staging/commits/pushes)

---

## 1. Exact Local PostgreSQL Record Counts

- **Organization ID:** `dafc3f27-6375-48a1-a647-a4b35bc1e17e`
- **Project ID:** `1a34d4d9-362b-4072-8d88-8cd54940e44c`
- **Repository ID:** `e77d7fb9-f24b-4e6f-b71f-19287607cbdd` (`sarishanasane-beep/INHERIT`, branch `master`, `status=synced`, `cursor=6afdf4e710031408b417e938ef788c05f0efce46`, `etag_c=True`, `etag_p=True`, `last_error=None`)

| Table / Metric | Exact Count | Notes |
|---|---:|---|
| `project_repositories` | **`1`** | Single tenant-scoped record |
| `repository_commits` | **`20`** (`20` unique SHAs) | `0` duplicates; **`4` with files, `16` with `changed_files_count = 0`** |
| `detail_complete` metadata | `0` true / `0` false / **`20` unset** | Synced before Part 20.7.2 added `detail_complete` |
| `repository_changed_files` | **`37`** (`35` unique paths) | `2` paths modified across multiple commits (normal) |
| `repository_pull_requests` | **`0`** | No PRs on the repo |
| `contribution_links` | **`0`** | None created yet |
| `source_records` (`github_%`) | **`57`** | `20` commits + `37` files |
| `code_components` (Code Map) | **`51`** | Populated and intact |

---

## 2. Recent `repository_sync_runs` History

| Run ID (short) | Completed (IST) | Status | Commits | PRs | Files | Reqs | Bytes | Error |
|---|---|---|---:|---:|---:|---:|---:|---|
| `2f237b59` | `2026-12-20 01:04:44` | `succeeded` | `0` | `0` | `0` | `3` | `5,475` | `None` |
| `5c9a46b7` | `2026-12-20 01:04:40` | `succeeded` | `0` | `0` | `0` | `3` | `5,477` | `None` |
| `bc9e910b` | `2026-12-20 00:52:38` | `partial` | `20` | `0` | `37` | `6` | `543,741` | `None` |
| `c3bd0da0` | `2026-12-20 00:46:43` | `failed` | `0` | `0` | `0` | `0` | `0` | `repo_not_found` (`main` branch 404) |
| `ba200717` | `2026-12-20 00:45:00` | `failed` | `0` | `0` | `0` | `0` | `0` | `repo_not_found` (`main` branch 404) |

---

## 3. Why the Latest Run Shows `0 commits, 0 PRs, 0 files` — And a Real Follow-Up Defect Found

1. **ETag `304 Not Modified`:** `etag_c=True` and `etag_p=True` were saved by run `bc9e910b`. On the next two runs (`5c9a46b7` and `2f237b59`), GitHub returned **`304 Not Modified`** (`reqs=3`: repo metadata + commits 304 + pulls 304; `bytes=5,475`).
2. **UI/API counter semantics (`GithubIntelligencePanel.tsx:274–280`):**
   - The UI displays **`r.latest_sync_run.commits_fetched`, `pulls_fetched`, and `files_processed`** — which are **per-run** counters, **not** cumulative repository totals (`20` commits, `37` files).
3. **Subtle defect uncovered (`partial` + ETag interaction):**
   - Run `bc9e910b` hit the old `512 KiB` byte budget (`543,741` bytes), leaving **`16 / 20` commits with `changed_files_count = 0`** and `detail_complete` unset.
   - Because `bc9e910b` still persisted `etag_commits`, subsequent retries received **`304 Not Modified`**, returned `commits=[]` and `partial=False`, and **prematurely flipped `repo.connection_status` to green `synced`**.
   - **Recommended minimal follow-up fix (not applied in this read-only audit):** Do not persist `etag_commits` / `etag_pulls` when `payload.partial` is `True` (and clear stale ETags when incomplete commits exist in DB).

---

## 4. Persistence, Timeline & Code Map Verification
- **20 commits & 37 files preserved?** **Yes** (`0` duplicate commit SHAs; `57` GitHub `SourceRecordModel` rows intact).
- **Contribution Timeline & Code Map populated?** **Yes** (`20` commits in DB, `51` `CodeComponent` rows).
- **Complete file detail across all 20 commits?** **No** — only **`4/20`** commits have file details persisted; **`16/20`** await detail fetch once the `partial` ETag issue is addressed.

---

## 5. Final Assessment
- **Data preservation:** **PASS** — all previously synced `20` commits, `37` files, `57` source records, and `51` Code Map components are intact.
- **Counter clarity:** **PARTIAL** — UI shows **per-run** counts (`Run: 0 commits, 0 PRs, 0 files`) without clarifying cumulative totals (`20` commits, `37` files).
- **Ready for normal use?** **PARTIAL** — safe and non-destructive, **but** needs the small follow-up fix to avoid persisting `etag_commits` / `etag_pulls` on `partial=True` runs so the remaining `16` commits get backfilled on retry.
