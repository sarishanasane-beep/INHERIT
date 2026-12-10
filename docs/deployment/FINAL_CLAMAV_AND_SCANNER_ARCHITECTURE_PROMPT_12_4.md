# INHERIT — Final ClamAV & Malware Scanning Architecture (Prompt 12.4)

**Date:** 2026-12-10  
**Implemented Files:** [uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py), [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py), [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [keyword_search.py](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py), [worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py), [clamd.conf](file:///D:/Projects/INHERIT/infra/clamav/clamd.conf), [freshclam.conf](file:///D:/Projects/INHERIT/infra/clamav/freshclam.conf), [staging_clamav_update.sh](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh), [target_host_clamav_benchmark.sh](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh)

---

## 1. Evaluation of All Five Malware Scanning Architectures (A–E)

| Architecture | Description | Fail-Closed | Physical Peak RAM (`Estimated`) | Extra Monthly Cost | Decision |
|---|---|---|---:|---:|---|
| **A. Uncontrolled Same-Host Container (`freshclamd` live inside `clamd` container)** | Default `clamav/clamav:1.4` | Yes | `~2,200–2,700 MiB` (ClamAV container alone) | ₹0 | **Rejected for `4 GB`:** Live `freshclam TestDatabases yes` + active `clamd` causes `>2.4 GiB` cgroup OOM spikes |
| **B. On-Demand Async Quarantine Worker Only** | Upload saves `pending_scan` -> worker scans asynchronously | Yes (`403` until `clean`) | Same `clamd` RAM while running (~1.4–1.8 GiB) | ₹0 | Kept available (`defer_scan_to_quarantine` + `scan_document_version` worker job), not required as primary UX change when `C` fits |
| **C. Controlled-Lifecycle Container (`clamd` only daemon; `stop -> freshclam TestDatabases yes -> start` cron at `03:15 IST`)** | Separates `freshclam` update burst temporally from live `clamd` | **Yes (`503` during 30–45s update)** | **`~1,400–1,800 MiB` (`mem_limit: 2048m`)** | **₹0** | **SELECTED PRIMARY ARCHITECTURE** (`TestDatabases yes` preserved, no live overlap) |
| **D. Separate Scanning Host (`2+ GB` scanner VM)** | Isolated scanner VPS over TLS/VPN | Yes | `0 MiB` added to API VM | `+₹550–₹750/mo` | **Rejected for initial ₹1,000 staging** (`doubles host count & cost`) |
| **E. Non-ClamAV Cloud AV API / Hash-Only Scanner** | Sends tenant files to 3rd-party API or checks weak hashes | Depends | Minimal | API fees / tenant privacy blocker | **Rejected** (`violates data privacy & weakens signature protection`) |

---

## 2. Hardened Upload -> Quarantine -> Scan -> Access State Machine

1. **Bounded Upload Stream (`workspace_routes.py`):** `read_upload_bounded(file, settings.max_upload_bytes)` streams `64 KiB` chunks and aborts immediately on `> 10 MiB`; `await file.close()` runs in `finally:`.
2. **Pre-Validation (`validate_upload(..., run_scanner=False)`):** Enforces filename, extension allowlist, MIME allowlist, `%PDF-` / JSON integrity, and computes SHA-256 `pre_checksum`.
3. **Non-Blocking Offloaded Scan (`anyio.to_thread.run_sync`):** Executes `run_malware_scan` in a worker thread (keeping uvicorn `--workers 1` asyncio event loop responsive for `/health`, `/ready`, and concurrent requests).
4. **Shared Concurrency & Deadline Control (`uploads.py`):**
   - `get_shared_scan_semaphore(host, port, max_concurrent_scans)` creates ONE `BoundedSemaphore(2)` shared across all HTTP requests targeting the same `clamd` endpoint (`queue_wait_seconds=2.0`, released in `finally:` on all exceptions/cancellations).
   - `_communicate_instream` enforces a total wall-clock `deadline = time.monotonic() + timeout_seconds` across chunk sends and reply reads.
   - Empty, malformed, truncated, timed-out, or saturated scans return `ScanResult(status="scan_failed")` -> HTTP `503` fail-closed.
5. **Digest Binding & Persistence (`document_service.py`):** Verifies `pre_scanned_checksum == checksum` (`ConflictError` on mismatch), stores bytes strictly under `<org_id>/<uuid><ext>`, persists `scan_status`, `scan_engine`, `scan_signature`, `scan_checksum`, and `scan_checked_at`.
6. **Terminal Infected Lock, Download Gate, & AI/Search Exclusion (`document_service.py`, `knowledge_service.py`, `keyword_search.py`):**
   - `ALLOW_SCAN_TRANSITIONS["infected"] = set()` (never flips clean).
   - Replacing with a new document version resets `scan_status` to `pending_scan` and `scan_checksum = None`.
   - `download_project_document` & `generate_document_download_url` enforce `doc.scan_status == 'clean'`, current `DocumentVersion.scan_status == 'clean'`, and `scan_checksum == checksum`.
   - **Prompt 12.4 Fix:** `search_project_knowledge` ([keyword_search.py](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py)) now left-joins `Document` on `external_ref` and excludes any linked source whose document is not `clean` with matching `scan_checksum` — preventing quarantined updates from leaking into search or `ask_project_assistant`!

---

## 3. Verified vs Target-Host Pending Benchmarks

- **Verified Locally (`test_infrastructure_remediation.py` + `test_staging_readiness.py`, mocked socket/scanner):**
  - Clean, EICAR detection (`422` + zero stored bytes), scanner unreachable (`503`), socket timeout (`503`), malformed reply (`503`), checksum mismatch (`403`/`409`), chunked oversize stream abort, concurrent semaphore saturation (`503`), shared semaphore identity across separate HTTP builds, non-blocking event-loop health probe during slow upload, duplicate scan job idempotency, mid-scan crash rollback preserving `pending_scan`, explicit retry after outage recovery, and search/assistant quarantine exclusion — **ALL PASSED locally**.
- **Pending Target Host (`Not tested — Docker unavailable locally`):** Execute [scripts/target_host_clamav_benchmark.sh](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) on the provisioned Linux VM before allowing tester access.
