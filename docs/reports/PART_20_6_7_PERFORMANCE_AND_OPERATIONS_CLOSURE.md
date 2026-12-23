# INHERIT — Part 20.6.7: Performance & Operations Closure

**Date:** 2026-12-20  
**Environment:** Local Windows dev (`PostgreSQL 17.12`, Spec v3.0 `144,340` bytes / `256` chunks)

| Metric | Repetitions | Cold / Warm | Measured Result | Caveat |
|---|---:|---|---|---|
| Retrieval (`build_evidence_pack`) | 5 | Cold + 4 warm | Cold `172.0 ms`; Warm **`29.9 – 33.9 ms`** (median `30.0 ms`) | Single-project corpus (`256` chunks); not a multi-tenant load test |
| DOCX parsing (`parse_docx_bytes`) | 1 | Cold | **`1,280.8 ms`** (`102,313` chars, `229` segments) | Single measurement; includes ZIP/XXE preflight |
| Live GLM inference (Part 20.4.2) | 5 queries | Live HTTP | **`2.93 s – 6.93 s`** | Network-dependent free tier |
| Frontend bundle (`vite build`) | 1 | — | **`550.28 kB` JS** (`144.87 kB` gzip), `25.33 kB` CSS | Rollup >500 kB advisory only |
| `npm audit` | 1 | — | **`0` vulnerabilities** | As of 2026-12-20 |

Backup/restore scripts and staging compose configuration remain syntax-verified; live cloud staging host and restore drill remain deferred pending infra/budget approval.
