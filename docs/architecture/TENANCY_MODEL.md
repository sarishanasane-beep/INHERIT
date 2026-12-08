# INHERIT — Multi-Tenancy Model

## 1. Tenant Context & Isolation

- **Tenant Unit:** An `Organization` (`organization_id`).
- **Workspace Unit:** A `Project` (`project_id`) owned by exactly one `Organization`.
- **Every Tenant Record Carries Context:** All project-scoped tables store both `organization_id` and `project_id`, with composite foreign keys `(organization_id, project_id) -> projects(organization_id, id)` in PostgreSQL so cross-organization project links are structurally impossible.

## 2. Pooled Connection Safety (Transaction-Local RLS)

In fast API requests using connection pooling:
1. Request authenticates user and validates `organization_id` membership.
2. Within an explicit SQLAlchemy transaction (`async with db.begin()` / `with db.begin()`), backend executes:
   ```sql
   SELECT set_config('app.current_organization_id', :org_id, true);
   ```
   (`is_local = true`, equivalent to `SET LOCAL`, which automatically resets when the transaction commits or rolls back).
3. **Never** use session-level `SET` on pooled connections.
4. Missing tenant context in RLS-protected queries resolves to empty/denied rather than exposing all rows.

## 3. Worker Isolation

Background jobs store explicit `organization_id` and optional `project_id`. Before processing any job, the worker opens a tenant-scoped transaction, sets `app.current_organization_id` locally, and verifies all referenced records belong to that `(organization_id, project_id)` pair.
