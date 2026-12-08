# INHERIT — API Conventions

**Namespace:** `/api/v1`  
**Framework:** FastAPI + Pydantic v2

## 1. Endpoint Structure

- Health: `GET /api/v1/health`
- Auth & Current User: `/api/v1/auth/...`
- Organizations: `/api/v1/organizations`
- Organization Members & Audit Logs: `/api/v1/organizations/{organization_id}/members`, `/api/v1/organizations/{organization_id}/audit-logs`
- Projects & Members: `/api/v1/organizations/{organization_id}/projects`, `/api/v1/organizations/{organization_id}/projects/{project_id}/members`
- Project Resources (all scoped under `/api/v1/organizations/{organization_id}/projects/{project_id}/...`):
  - `tasks`, `conversations`, `documents`, `decisions`, `questions`, `code-map`, `knowledge`, `assistant`, `member-cards`, `handovers`, `integrations`
- Notifications: `/api/v1/notifications`

## 2. Request, Response, and Error Standards

- **Request ID:** Every response includes `X-Request-ID` propagated into structured logs.
- **Consistent Error Envelope:**
  ```json
  {
    "error": {
      "code": "forbidden",
      "message": "Human-readable safe error message",
      "request_id": "..."
    }
  }
  ```
- **No Existence Leakage:** Cross-organization or unauthorized resource lookups return `403` or `404` consistently without leaking whether records exist in another tenant.
- **Pagination:** List endpoints accept `limit` (bounded, default 50, max 200) and `offset` (default 0) and return `{ "items": [...], "total": int, "limit": int, "offset": int }`.
- **No Stack Traces or Secrets:** Unhandled exceptions return a sanitized `500` envelope with `request_id`.
