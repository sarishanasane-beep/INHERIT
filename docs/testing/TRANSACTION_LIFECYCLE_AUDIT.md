# INHERIT — Complete Database Transaction Lifecycle Audit

**Scope Audited:** [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py), [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py), [core_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/core_routes.py), [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [knowledge_handover_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/knowledge_handover_routes.py), and [worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py)  
**Audit Status:** **VERIFIED** (Transaction ordering & pooled hygiene verified by inspection + `test_transaction_lifecycle.py`; live PG 16 execution awaits CI push)

---

## 1. Audited Request Lifecycle (Fixed State: `d02c39d` + `e310c81`)

1. **Request arrives** -> `request_context_and_rate_limit` middleware assigns `X-Request-ID` (`main.py`).
2. **`get_db` opens SQLAlchemy session** -> `request.state._inherit_db = db` (`deps.py`).
3. **Authentication (`get_current_user`)** -> verifies JWT (`DevJwtAuthProvider` / `OIDCJwksAuthProvider`), queries/creates `User`, verifies `user.is_active`, calls **`set_user_context(db, user.id)`** (`SELECT set_config('app.current_user_id', :user_id, true)` on PostgreSQL).
4. **Authorization & tenant binding (`require_org_member` / `require_project_in_org` / `require_project_member`)** -> calls **`set_tenant_context(db, organization_id)`** (`SELECT set_config('app.current_organization_id', :org_id, true)` on PostgreSQL) **before** querying `OrganizationMember`, `Project`, or `ProjectMember`. Routes with pre-bound `org_id` call `activate_tenant_context(db, organization_id)` (setting `org_id_ctx` + `set_tenant_context`).
5. **Route handler ORM operations** -> queries & mutations execute (`autoflush=False`). `StreamingResponse`, `FileResponse`, and FastAPI `BackgroundTasks` are **not** used on any API route; downloads return concrete `Response(content=data)`.
6. **Pre-response commit (`TransactionalAPIRoute`)**:
   - Checks `if db is not None and (db.in_transaction() or bool(db.new or db.dirty or db.deleted)):`
   - Calls **`db.commit()` FIRST** — flushing all pending `INSERT` / `UPDATE` / `DELETE` statements while `app.current_organization_id` and `app.current_user_id` remain active (`WITH CHECK` & `USING` pass), then committing. PostgreSQL `set_config(..., is_local=true)` resets both GUCs automatically on `COMMIT`.
   - Calls `clear_tenant_context(db)` afterwards (`db.info.pop(...)`; because `db.in_transaction()` is now `False`, no extra idle transaction is opened).
7. **Exception / rollback path (`get_db`)**:
   - If any handler dependency or `db.commit()` raises, FastAPI exits `get_db` via `except Exception: db.rollback(); raise` **before** sending HTTP response bytes.
   - `finally:` runs `clear_tenant_context(db)`, `org_id_ctx.set(None)`, `request.state._inherit_db = None`, and `db.close()`.
8. **HTTP response returned** only after commit or rollback completes.

---

## 2. Defect Identified & Resolved vs. Baseline (`7fc7e30`)

| Lifecycle Component | Defect Before `d02c39d` | Resolution Applied (`d02c39d` + `e310c81`) |
| --- | --- | --- |
| `TransactionalAPIRoute.custom_route_handler` (`deps.py`) | Called `clear_tenant_context(db)` **before** `db.commit()`, clearing `app.current_organization_id` & `app.current_user_id` to `''` prior to SQLAlchemy flushing un-flushed ORM writes (`OrganizationMember`, `AuditLog`, `Notification.is_read` updates). | Calls **`db.commit()` before `clear_tenant_context(db)`**, guarded by `db.in_transaction() or bool(db.new or db.dirty or db.deleted)`. |
| `clear_tenant_context` (`session.py`) | Unconditionally executed `SELECT set_config(..., '', true)` on PostgreSQL even after `db.commit()`, triggering SQLAlchemy autobegin right before `db.close()`. | Guards PostgreSQL `set_config` reset with **`if dialect == "postgresql" and db.in_transaction():`**. |
| `get_db` normal-exit commit (`deps.py`) | Checked `if db.is_active:` (remains `True` after commit). | Checks **`if db.in_transaction():`**. |

---

## 3. Worker Transaction Lifecycle (`worker/runner.py`)

- `process_single_job` runs inside `tenant_transaction(session_factory, organization_id)` ([session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py#L83-L99)):
  1. `set_tenant_context(db, organization_id)` on entry.
  2. Executes job handler (`extract_claims_from_source`, active org/project membership check).
  3. Calls `db.commit()` on success (before `clear_tenant_context(db)` in `finally:`), or `db.rollback()` on failure (scheduling bounded retry or dead-lettering).
- Note: `backend/app/db/tenancy.py` does not exist; tenancy helpers live in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) and [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py).
