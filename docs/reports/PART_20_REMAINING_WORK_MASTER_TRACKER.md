# INHERIT — Part 20 Remaining Work Master Tracker (Updated — Part 20.6)

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`

| ID | Task | Phase | Priority | Original Status | Current Status | Evidence | Final Owner / Approval |
|---|---|---|---|---|---|---|---|
| `B-01` | Classify 3 non-RLS PostgreSQL tables (`alembic_version`, `users`, `organizations`) | 20.6.1 | High | `OPEN` | **`CLOSED`** | `PART_20_6_1_POSTGRESQL_RLS_EXCEPTION_CLOSURE.md` (`43/43` classified, `40/40` tenant tables `RLS+FORCE`) | Engineering (done) |
| `B-02` | Fix `A4` DOCX Section 46 table separation | 20.4.1–20.4.2 | High | `OPEN` | **`CLOSED`** | XML body order in `parsers.py`; `Table 2` in chunk `242`; live `A4` passed | Engineering (done) |
| `B-03` | Fix `C1` `output_budget_exhausted` | 20.4.1–20.4.2 | High | `OPEN` | **`CLOSED`** | Compact `v2.2-assistant`; live `C1` passed in `6.7s` | Engineering (done) |
| `B-04` | Confirm 24 proposed claim adjudications (`20 SUPPORTED`, `4 PARTIALLY_SUPPORTED`) | 20.4.5 / 20.6.2 | High | `PENDING_APPROVAL` | **`DEVELOPER_APPROVAL_REQUIRED`** | `PART_20_4_5_DEVELOPER_ADJUDICATION_CONFIRMATION.md`, `PART_20_6_2_FINAL_CITATION_ADJUDICATION_STATUS.md` | Developer |
| `B-05` | Commit & push Parts 20.1–20.6; run remote CI (PG16 `NOBYPASSRLS`) | 20.6.11 | High | `PENDING_APPROVAL` | **`DEVELOPER_APPROVAL_REQUIRED`** | `PART_20_6_11_GIT_AND_REMOTE_CI_READINESS.md` | Developer |
| `B-06` | Commercial AI provider license / production adapter | 20.5.3 / 20.6.4 | High | `BLOCKED_EXTERNAL` | **`EXTERNAL_DEPENDENCY`** | `bharatcode_dev.py` restricted to dev/test | Developer / Vendor |
| `B-07` | Low-cost private beta staging host (OIDC, TLS, ClamAV, backup drill) | 20.5.5 / 20.6.7 | High | `DEFERRED` | **`EXTERNAL_DEPENDENCY`** | Budget/infra boundary | Developer |
| `B-08` | Local PG has only `postgres` superuser role | 20.6.1 | Low | `OPEN` | **`ACCEPTED_LIMITATION`** | Verified in CI PG16 `NOBYPASSRLS` at `6afdf4e`; re-run covered by `B-05` | Engineering / CI |
| `B-09` | Expand live LLM eval beyond 5/22 dataset questions | 20.5.2 / 20.6.3 | Low | `DEFERRED` | **`ACCEPTED_LIMITATION`** | Free-tier scope | Optional |
| `B-10` | `answer_preview` truncated at 400 chars in Part 20.4.2 JSON | 20.4.3 / 20.6.2 | Low | `OPEN` | **`ACCEPTED_LIMITATION`** | All 24 full claims & excerpts intact | None |
| `OPT-1` | Preserve qualifiers & scope negative claims in `v2.3-assistant` | 20.5.2 | Medium | `PLANNED` | **`PLANNED`** | `A3-C1`, `A3-C3`, `D1-C1` lessons | Optional |
| `OPT-2` | Code-split `550.28 kB` frontend JS bundle | 20.5.6 | Low | `OPTIONAL` | **`OPTIONAL`** | Vite build advisory | Optional |
| `OPT-3` | Set `path_separator` in `alembic.ini` to silence deprecation warnings | 20.5 | Low | `OPTIONAL` | **`OPTIONAL`** | pytest warning output | Optional |

## Part 20.7 — GitHub Integration Completion (2026-12-20)

| ID | Task | Phase | Priority | Status | Evidence | Final Owner |
|---|---|---|---|---|---|---|
| `GH-01` | Fix `main` vs. `master` branch-404 error classification | 20.7.1 | High | **`CLOSED`** | `test_github_branch_not_found.py`; `PART_20_7_1_GITHUB_CONNECTION_FAILURE_DIAGNOSIS.md` | Engineering |
| `GH-02` | Raise byte budget conservatively (`512 KiB` → `1.5 MB`), deduplicate warnings, add `detail_complete` | 20.7.2 | High | **`CLOSED`** | `test_github_sync_budget.py`; `PART_20_7_2_GITHUB_SYNC_BUDGET_AND_INCREMENTAL_SYNC.md` | Engineering |
| `GH-03` | Prevent partial ETags & recover incomplete commits on HTTP `304` | 20.7.3–20.7.4 | High | **`CLOSED`** | `test_github_etag_recovery.py`; `PART_20_7_4_ETAG_AND_INCOMPLETE_SYNC_RECOVERY.md` | Engineering |
| `GH-04` | Live controlled recovery sync on `sarishanasane-beep/INHERIT` (`master`) | 20.7.5 | High | **`COMPLETE_WITH_LIMITATIONS`** | Run `e53566b6`: `139` files (`+102`), `89` unique paths, `159` sources, `115` Code Map components; `2` complete, `7` truncated/partial, `11` unset pending next sync click | User / Engineering |
| `GH-05` | Recover remaining 11 legacy commits & add `bounded_complete` distinction | 20.7.6 | High | **`COMPLETE_WITH_LIMITATIONS`** | `20/20` commits have files (`345` records, `191` unique paths, `365` sources, `155` Code Map components; `4` `COMPLETE`, `16` `INTENTIONALLY_BOUNDED`, `0` unset); `11 passed` pytest | Engineering |
