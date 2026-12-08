# INHERIT — API Coverage Matrix (Workstream E)

All endpoints live under `/api/v1` and return sanitized JSON envelopes with `X-Request-ID`.

| Method | Path | Auth | Required Role | Org/Project Scope | Test Coverage |
|---|---|---|---|---|---|
| `GET` | `/api/v1/health` | Public | None | N/A | `test_health_readiness_and_worker_reliability` |
| `GET` | `/api/v1/ready` | Public | None | DB/Worker/AI probe | `test_health_readiness_and_worker_reliability` |
| `POST` | `/api/v1/auth/dev-login` | Dev/Test only | None | N/A | `test_full_mvp_knowledge_and_handover_journey` |
| `GET` | `/api/v1/auth/me` | Bearer | Any active user | User | `test_jwt_verification_edge_cases` |
| `POST/GET` | `/api/v1/organizations` | Bearer | Any / Org Member | Org | `test_full_mvp_knowledge_and_handover_journey` |
| `POST/GET` | `/api/v1/organizations/{org_id}/members` | Bearer | Org Admin / Org Member | Org | `test_cross_tenant_isolation_and_privacy_boundaries` |
| `GET` | `/api/v1/organizations/{org_id}/audit-logs` | Bearer | Org Admin/Owner | Org (paginated) | `core_routes.py` |
| `POST/GET` | `/api/v1/organizations/{org_id}/projects` | Bearer | Org Member | Org + Project Member | `test_cross_tenant_isolation_and_privacy_boundaries` |
| `POST/GET` | `/api/v1/.../projects/{pid}/members` | Bearer | Project Admin / Member | Org + Project | `test_full_mvp_knowledge_and_handover_journey` |
| `GET` | `/api/v1/.../overview` | Bearer | Standard Project Role | Org + Project | `workspace_routes.py` |
| `POST/GET/PATCH` | `/api/v1/.../tasks`, `/tasks/{tid}`, `/history`, `/dependencies` | Bearer | Write / Standard | Org + Project (paginated) | `test_full_mvp_knowledge_and_handover_journey`, `test_security_hardening.py` |
| `POST/GET` | `/api/v1/.../conversations`, `/messages` | Bearer | Write / Standard + Owner for `private_ai` | Org + Project + Owner | `test_cross_tenant_isolation_and_privacy_boundaries` |
| `POST/GET` | `/api/v1/.../documents`, `/versions`, `/download` | Bearer | Write / Standard | Org + Project | `test_full_mvp_knowledge_and_handover_journey`, `test_upload_signature_and_storage_rollback` |
| `POST/GET` | `/api/v1/.../decisions` | Bearer | Write / Standard | Org + Project | `test_full_mvp_knowledge_and_handover_journey` |
| `POST/GET/PATCH` | `/api/v1/.../questions`, `/questions/{qid}` | Bearer | Write / Standard | Org + Project | `test_full_mvp_knowledge_and_handover_journey` |
| `POST/GET` | `/api/v1/.../code-map/components`, `/relationships`, `/code-map` | Bearer | Write / Standard | Org + Project | `test_full_mvp_knowledge_and_handover_journey` |
| `POST/GET` | `/api/v1/.../knowledge/sources`, `/facts`, `/extract`, `/search`, `/corrections` | Bearer | Write / Standard / Admin | Org + Project | `test_full_mvp_knowledge_and_handover_journey` |
| `POST` | `/api/v1/.../assistant/ask`, `/messages/{mid}/share` | Bearer | Write + Convo Owner | Org + Project + Owner | `test_full_mvp_knowledge_and_handover_journey` |
| `GET` | `/api/v1/.../member-cards/{uid}` | Bearer | Standard | Org + Project | `test_full_mvp_knowledge_and_handover_journey` |
| `POST/GET` | `/api/v1/.../handovers`, `/versions`, `/approve`, `/publish-grant`, `/grants/{gid}/revoke`, `/onboarding`, `/acknowledge` | Bearer | Write / Admin / Departing / Incoming Grant | Org + Project + Grant | `test_full_mvp_knowledge_and_handover_journey`, `test_handover_stale_version_duplicate_approval_and_expiry` |
| `POST` | `/api/v1/.../integrations/github`, `/sync` | Bearer | Project Admin | Org + Project | `test_ssrf_port_query_and_dns_rebinding_checks` |
| `GET/POST` | `/api/v1/notifications`, `/notifications/{id}/read` | Bearer | Recipient User | User | `core_routes.py` |
