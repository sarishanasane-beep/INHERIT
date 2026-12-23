# INHERIT — Part 20.7.6: Final GitHub Recovery Completion & Acceptance Report

**Date:** 2026-12-20  
**Repository:** `sarishanasane-beep/INHERIT` (branch `master`)  
**Final Acceptance Decision:** **`GITHUB_INTEGRATION_COMPLETE_WITH_DOCUMENTED_LIMITATIONS`**

---

## 1. Recovery Run Summary

| Run | Run ID (short) | Status | Commits | Files | Reqs | Bytes |
|---|---|---|---:|---:|---:|---:|
| Prior (20.7.5) | `e53566b6` | `partial` | `9` | `139` | `11` | `1,507,884` |
| Pass 1 (20.7.6) | `33f804d9` | `partial` | `10` | `203` | `12` | `1,543,783` |
| Pass 2 (20.7.6) | `6c7c953f` | `partial` | `8` | `139` | `10` | `1,511,455` |
| Pass 3 (20.7.6) | `5a854d89` | `partial` | `1` | `40` | `4` | `455,346` |

## 2. Final Before vs. After PostgreSQL Counts

| Metric | Before (Part 20.7.3) | After (Part 20.7.5) | Final (Part 20.7.6) |
|---|---:|---:|---:|
| Repository commits / Unique SHAs | `20` / `20` | `20` / `20` | **`20` / `20`** (`0` dups) |
| Commits with file details | `4` | `9` | **`20 / 20` (100%)** |
| `COMPLETE` (`detail_complete=True`) | `0` | `2` | **`4`** |
| `INTENTIONALLY_BOUNDED` (`diff_truncated` / `>40` files) | `0` | `7` | **`16`** (`15` full-file-list + `1` at `40/54` cap) |
| `RECOVERABLE_PENDING` (unset / `0` files) | `20` | `11` | **`0`** |
| Changed-file records | `37` | `139` | **`345`** |
| Unique file paths | `35` | `89` | **`191`** |
| GitHub `SourceRecordModel` rows | `57` | `159` | **`365`** |
| Code Map `CodeComponent` rows | `51` | `115` | **`155`** |

## 3. Commit-by-Commit Classification (All 20 Commits)

| # | SHA | `detail_complete` | Available | Stored | Truncated | Classification |
|---:|---|---|---:|---:|---:|---|
| 1 | `6afdf4e` | `False` | `24` | `24` | `12` | `INTENTIONALLY_BOUNDED` |
| 2 | `9e37c0b` | `True` | `2` | `2` | `0` | `COMPLETE` |
| 3 | `d30016d` | `False` | `7` | `7` | `2` | `INTENTIONALLY_BOUNDED` |
| 4 | `9aa2d2a` | `False` | `4` | `4` | `1` | `INTENTIONALLY_BOUNDED` |
| 5 | `4c933dc` | `False` | `20` | `20` | `4` | `INTENTIONALLY_BOUNDED` |
| 6 | `fb484ac` | `False` | `9` | `9` | `2` | `INTENTIONALLY_BOUNDED` |
| 7 | `913ab75` | `True` | `1` | `1` | `0` | `COMPLETE` |
| 8 | `463131b` | `False` | `32` | `32` | `10` | `INTENTIONALLY_BOUNDED` |
| 9 | `4e0e3fb` | `False` | `40` | `40` | `12` | `INTENTIONALLY_BOUNDED` |
| 10 | `729846a` | `False` | `35` | `35` | `11` | `INTENTIONALLY_BOUNDED` |
| 11 | `95946ae` | `False` | `37` | `37` | `15` | `INTENTIONALLY_BOUNDED` |
| 12 | `ca10942` | `False` | `5` | `5` | `2` | `INTENTIONALLY_BOUNDED` |
| 13 | `eb81b27` | `False` | **`54`** | **`40`** | `11` | `INTENTIONALLY_BOUNDED` *(file cap `40`)* |
| 14 | `7eef914` | `False` | `25` | `25` | `2` | `INTENTIONALLY_BOUNDED` |
| 15 | `853ec3f` | `False` | `13` | `13` | `2` | `INTENTIONALLY_BOUNDED` |
| 16 | `f82762b` | `False` | `35` | `35` | `4` | `INTENTIONALLY_BOUNDED` |
| 17 | `6f2c350` | `True` | `5` | `5` | `0` | `COMPLETE` |
| 18 | `4bc7377` | `False` | `2` | `2` | `1` | `INTENTIONALLY_BOUNDED` |
| 19 | `ec203c1` | `True` | `6` | `6` | `0` | `COMPLETE` |
| 20 | `5416ab3` | `False` | `3` | `3` | `1` | `INTENTIONALLY_BOUNDED` |

## 4. Byte-Budget Enforcement Finding
`_budget_ok()` checks `total_bytes >= max_bytes` **before** issuing the next HTTP request (soft cap before request, so in-flight JSON responses are never severed mid-body). That explains the small `0.5%–2.9%` overshoot (`1,507,884`–`1,543,783` vs. `1,500,000`). Individual responses remain strictly capped at `2 MiB` (`_MAX_SINGLE_RESPONSE_BYTES`).

## 5. Key Minimal Fix (`bounded_complete`)
Added `bounded_complete: bool = False` (`total_files_available <= max_files and len(files_norm) == total_files_available`) in `github_public.py` and persisted it in `raw_metadata_json` (`github_sync_service.py`). Commits with `bounded_complete=True` are skipped on future retries (preventing infinite re-fetching of diffs truncated at `8,192` bytes) while `detail_complete` stays truthfully `False`.

## 6. Verification Results
- `test_github_etag_recovery.py` + `test_github_sync_budget.py` + `test_github_branch_not_found.py` + `test_github_contribution_intelligence.py`: **`11 passed, 1 warning in 24.46s`** (`PYTEST_EXIT=0`).
- `git diff --check`: **exit `0`** (LF/CRLF notices only).
- **No `.env` edits, migrations, destructive DB ops, Git staging/commits/pushes, or deployments.**

## 7. Remaining Documented Limitations
- `eb81b27` has `54` files on GitHub and `40` stored due to `github_sync_max_files_per_commit = 40` (repo status truthfully remains `partial`).
- `15` commits have bounded diff excerpts (`diff_truncated=True` at `8,192` bytes per file).
- Private repository OAuth remains out of scope for the MVP.

**Final Decision:** **`GITHUB_INTEGRATION_COMPLETE_WITH_DOCUMENTED_LIMITATIONS`**
