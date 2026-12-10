# INHERIT — Database Design

**Database Engine:** PostgreSQL (target production/staging), SQLAlchemy 2 ORM, Alembic migrations.  
**Primary Key Strategy:** UUID strings / UUIDs (non-guessable identifiers) with `created_at` and `updated_at` timestamps on all entities.

## 1. Core Entity Groups (Aligned with Master Spec Section 35.1)

1. **Identity & Tenancy:** `users`, `organizations`, `organization_members`, `audit_logs`
2. **Projects & Access:** `projects`, `project_members`, `invitations` (interface/model ready)
3. **Collaboration & Tasks:** `tasks`, `task_dependencies`, `task_history`, `conversations`, `conversation_participants`, `messages`
4. **Documents & Sources:** `documents`, `document_versions`, `source_records`, `source_chunks` (`uq_source_chunk_version_index`, composite `(organization_id, project_id)` FKs, page/section/row provenance, char offsets, SHA-256 chunk checksums, PostgreSQL `ENABLE` + `FORCE ROW LEVEL SECURITY` via migration `20261210_0006`)
5. **Knowledge Engine:** `extracted_claims`, `derived_claims`, `knowledge_facts` (with `chunk_id`, `location_label`, `contradicts_fact_ids_json`, `superseded_by_id`), `correction_requests`, `technical_decisions`, `open_questions`
6. **Code Map & Member Cards:** `code_components`, `code_relationships`, `member_knowledge_cards`
7. **Handover Engine:** `handovers`, `handover_versions`, `handover_items`, `handover_approvals`, `handover_access_grants`, `handover_acknowledgements`
8. **Operations & AI Accounting:** `notifications`, `background_jobs`, `integration_connections`, `ai_usage_records`

## 2. Structural Integrity Rules

- **Mandatory Tenant Ownership:** Every tenant-owned table includes `organization_id` (and `project_id` for project-scoped tables).
- **Composite Foreign Keys:** Where applicable in PostgreSQL, `(organization_id, project_id)` composite foreign keys prevent linking a child record in Org A to a project in Org B.
- **Task Status vs. Handover Disposition:** `tasks.status` (`backlog`, `to_do`, `in_progress`, `in_review`, `blocked`, `completed`, `cancelled`) is stored separately from handover item dispositions (`continue_as_is`, `needs_rework`, `blocked`, `drop`).
- **Migrations:** All schema changes are managed through versioned Alembic migrations (`backend/migrations/`). `Base.metadata.create_all()` is used only for ephemeral isolated unit test fixtures, never for staging/production deployments.
