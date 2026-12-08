# INHERIT — Tenant Isolation & Privacy Test Matrix (Workstream C)

## Test Fixture Roles & Boundaries
- **Tenants:** Organization A (`org_a`), Organization B (`org_b`)
- **Projects:** Project A (`proj_a` in Org A), Project B (`proj_b`)
- **Actors:** Org A Owner (non-member of `proj_a`), Project A Owner/Admin, Member A, Member B, Departing Member, Incoming Member (`incoming_member`), Org B Owner

## Security Verification Matrix

| Isolation Vector | Mechanism Verified | Test Coverage |
|---|---|---|
| Cross-organization project/task/doc/handover access | Backend `require_org_member` + `scoped_select` + `get_scoped_or_404` (`404` without existence leakage) | `test_cross_tenant_isolation_and_privacy_boundaries` |
| Cross-organization DB linkage | Composite FK `(organization_id, project_id) -> projects(organization_id, id)` + `fk_integration_connections_org_project` | `test_composite_fk_prevents_cross_org_project_link` |
| Cross-organization user assignment (`assignee_user_id`, `assigned_user_id`, `owner_user_id`) | `_verify_org_user_reference` checks `OrganizationMember` | `test_cross_tenant_user_assignment_and_escalation_blocked` |
| Org Owner accessing unjoined project | `require_project_member` rejects non-members (`403`) | `test_cross_tenant_isolation_and_privacy_boundaries` |
| Vertical privilege escalation (`viewer` write) | `allowed_roles=PROJECT_WRITE_ROLES` (`403`) | `test_cross_tenant_user_assignment_and_escalation_blocked` |
| Private AI conversation privacy (`private_ai`) | Filtered out for other members, project owners, and org owners (`403`) unless explicitly shared | `test_cross_tenant_isolation_and_privacy_boundaries` |
| Incoming-member scoped handover access | `has_active_handover_grant` checks published version, expiry, and revocation (`403` when draft/expired/revoked) | `test_full_mvp_knowledge_and_handover_journey`, `test_handover_stale_version_duplicate_approval_and_expiry` |
| PostgreSQL RLS (DB layer) | Alembic migration `20261209_0002` + `set_config('app.current_organization_id', ..., true)` | Offline DDL verified; live PG test in `test_postgresql_rls.py` **SKIPPED** (no PG on host) |
