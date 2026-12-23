# INHERIT — Part 20.6.5: Security & Privacy Closure

**Date:** 2026-12-20  
**Status:** **CLOSED (local controls verified; remote PG16 `NOBYPASSRLS` CI pending push)**

- **Catalog RLS:** `40/43` tables `RLS_ENABLED` + `FORCE_RLS` (`46` policies); remaining `3` tables (`alembic_version`, `users`, `organizations`) formally classified in `PART_20_6_1_POSTGRESQL_RLS_EXCEPTION_CLOSURE.md`.
- **Auth & RBAC:** Unauthenticated `401`, org-owner-without-project-membership `403`, `incoming_member` denied general assistant & full tasks (`403`).
- **Upload & parser bounds:** ZIP-bomb, entry-count, ratio, XXE (`defusedxml`), path traversal, timeout & char bounds enforced.
- **Prompt injection & citation isolation:** XML evidence fencing + `_strip_prompt_injection_lines()` + deterministic `validate_assistant_answer()` stripping invalid/cross-tenant IDs.
- **Dependencies & secrets:** `npm audit` = `0` vulns; `SECRET_SCAN_COUNT=0`; `.env` untouched.
