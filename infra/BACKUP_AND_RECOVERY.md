# INHERIT — Backup and Disaster Recovery Plan (Targets Pending Restore Verification)

## Proposed Recovery Targets (Not Yet Live-Verified)
- **Target RPO (Recovery Point Objective):** `<= 1 hour` (automated PostgreSQL WAL archiving / point-in-time recovery + versioned object storage).
- **Target RTO (Recovery Time Objective):** `<= 4 hours` (provision clean PostgreSQL instance, restore snapshot, replay WAL, restore object storage bucket, run smoke checks).

*Note:* Per Master Specification v3.0 Section 38.3, backups are not considered verified until an isolated restore test has been executed and recorded with date, result, and identified issues.
