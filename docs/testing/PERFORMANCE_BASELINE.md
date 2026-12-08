# INHERIT Local Performance Baseline

**Benchmark Script:** [benchmark_local.py](file:///D:/Projects/INHERIT/scripts/benchmark_local.py)  
**Environment:** Windows 11 local host, Python `3.12.10`, SQLite local file DB, `AI_PROVIDER_MODE=mock`, FastAPI `TestClient` (`uvicorn`/browser stack excluded), `NODE_ENV=production` Vite bundle.

> [!NOTE]
> All AI endpoints in this baseline use the deterministic `mock` provider (`AI_PROVIDER_MODE=mock`). Real LLM network latency (e.g., BharatCode provider) and PostgreSQL network/RLS overhead are **not** included in these numbers.

---

## 1. Local API & Database Query Measurements

Measured in `scripts/benchmark_local.py` with 25 seeded project tasks and an uploaded Markdown document:

| Operation | Iterations | Min (ms) | Median (ms) | p95 (ms) | Max (ms) | Avg SQL Queries |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `health` (`GET /api/v1/health`) | 20 | 6.09 | 7.66 | 10.73 | 18.17 | 0.0 |
| `overview` (`GET .../overview`) | 20 | 12.80 | 13.50 | 19.68 | 23.44 | 9.0 |
| `list_tasks_25` (`GET .../tasks`) | 20 | 12.08 | 14.35 | 22.91 | 23.33 | 5.0 |
| `knowledge_search` (`GET .../knowledge/search?q=HMAC`) | 20 | 14.49 | 19.56 | 31.26 | 83.55 | 11.0 |
| `knowledge_extract_mock` (`POST .../knowledge/extract`) | 10 | 27.72 | 29.51 | 40.41 | 41.13 | 10.0 |
| `assistant_ask_mock` (`POST .../assistant/ask`) | 10 | 31.46 | 35.92 | 60.94 | 78.31 | 17.0 |
| `handover_create` (`POST .../handovers`) | 10 | 34.27 | 50.08 | 64.91 | 104.10 | 17.0 |
| `document_download` (`GET .../documents/{id}/download`) | 20 | 11.99 | 13.00 | 19.56 | 20.77 | 5.0 |

---

## 2. Frontend Production Bundle Sizes

Measured from `npm run build` (`tsc -b && vite build`) in [vite.config.ts](file:///D:/Projects/INHERIT/frontend/vite.config.ts):

| Asset | Raw Size (bytes) | Gzip Size |
| --- | ---: | ---: |
| `frontend/dist/index.html` | 472 | 0.33 kB |
| `frontend/dist/assets/index-CUHvlB73.css` | 15,948 | 3.60 kB |
| `frontend/dist/assets/index-CR7K_6SV.js` | 348,845 | 94.64 kB |

---

## 3. Known Scaling Considerations

- **Keyword search (`knowledge_search`):** Currently scans scoped records via SQLAlchemy `LIKE`/token matching. For multi-thousand document corpora on PostgreSQL, `tsvector` + GIN full-text indexes should be added in a migration before beta scaling.
- **Synchronous mock vs async worker AI extraction:** In production/beta with external LLM calls, extraction and handover compilation should be queued via `worker/runner.py` rather than blocking HTTP worker threads.
