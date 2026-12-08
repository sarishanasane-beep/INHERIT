# INHERIT — Background Job Reliability Report (Workstream L)

## Worker Architecture (`worker/runner.py`)
- Executes inside an explicit `tenant_transaction(session_factory, organization_id)` setting transaction-local tenant context (`set_config(..., true)` on PostgreSQL).
- Enforces non-empty `organization_id`, idempotency keys (`uq_job_org_idempotency`), bounded `max_attempts` (`3`), and active `ProjectMember` write-role re-verification before running delayed `extract_source_knowledge` jobs.
- Emits structured correlation logs (`job_id`, `organization_id`, `project_id`, `job_type`, `attempt`, `status`, `error_category`) without logging sensitive document or prompt payloads.

## Verified Reliability Scenarios (`test_security_hardening.py` & `test_end_to_end_mvp_api.py`)
- Duplicate job enqueue with identical `idempotency_key` returns the same `BackgroundJob`: **PASSED**
- Missing `organization_id` raises `ValueError`: **PASSED**
- Revoked project write access (`viewer`) fails job safely with `PermissionError`: **PASSED**
- Unknown `job_type` fails cleanly without infinite retries: **PASSED**
- Job cancellation (`cancel_tenant_job`) transitions queued job to `cancelled`: **PASSED**
- **Limitation:** No Redis queue broker or standalone daemon supervisor is active locally; jobs are invoked deterministically via `process_single_job`.
