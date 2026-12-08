# INHERIT — SSRF and External Integration Security Review (Workstream H)

## Public GitHub Integration Controls (`backend/app/security/url_safety.py`, `backend/app/integrations/github_public.py`)

1. **Strict URL Allowlisting:**
   - Permits only `https://github.com/<owner>/<repo>` (`.git` suffix normalized).
   - Rejects `http://`, `file://`, embedded `user:pass@` credentials, query strings, fragments, non-443 ports (`:8443`), and IP-literal hosts (`127.0.0.1`).
2. **DNS Rebinding & Private Network Defense:**
   - `assert_public_dns_resolution("api.github.com")` resolves addresses prior to outbound requests and rejects private (`10/8`, `172.16/12`, `192.168/16`), loopback (`127.0.0.0/8`, `::1`), link-local (`169.254/16`), IPv4-mapped IPv6 (`::ffff:127.0.0.1`), multicast, reserved, and unspecified IPs.
   - `httpx.Client(..., follow_redirects=False)` prevents redirect-based SSRF to internal networks.
3. **Private Repositories:** Explicitly rejected (`private_repo_unsupported`, `403`) and deferred per MVP specification.
4. **Tests (`test_ssrf_port_query_and_dns_rebinding_checks`):** Verified all unsafe URL variants and mocked private-IP DNS rebinding rejection.
