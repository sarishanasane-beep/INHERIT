"""Repeatable local performance benchmark for INHERIT API, retrieval, and bundle size."""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402


def _measure(fn, iterations: int = 20) -> dict[str, float]:
    times_ms: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        times_ms.append((time.perf_counter() - start) * 1000.0)
    times_sorted = sorted(times_ms)
    p95_idx = max(0, min(len(times_sorted) - 1, int(0.95 * len(times_sorted)) - 1))
    return {
        "iterations": iterations,
        "min_ms": round(min(times_sorted), 2),
        "median_ms": round(statistics.median(times_sorted), 2),
        "p95_ms": round(times_sorted[p95_idx], 2),
        "max_ms": round(max(times_sorted), 2),
    }


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = Settings(
            inherit_env="test",
            database_url=f"sqlite:///{(tmp_path / 'bench.db').as_posix()}",
            local_storage_root=(tmp_path / "storage").as_posix(),
            auth_provider_mode="dev_jwt",
            auth_jwt_secret="bench-local-secret-key-at-least-32-bytes",
            ai_provider_mode="mock",
        )
        app = create_app(settings, init_sqlite_schema=True)
        client = TestClient(app)

        query_count = 0

        def _count_queries(*_args) -> None:
            nonlocal query_count
            query_count += 1

        event.listen(app.state.engine, "before_cursor_execute", _count_queries)

        login = client.post(
            "/api/v1/auth/dev-login",
            json={"email": "bench@inherit.local", "display_name": "Bench Lead"},
        ).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        org = client.post(
            "/api/v1/organizations",
            json={"name": "Bench Org", "slug": "bench-org"},
            headers=headers,
        ).json()
        proj = client.post(
            f"/api/v1/organizations/{org['id']}/projects",
            json={"name": "Bench Project", "slug": "bench-proj"},
            headers=headers,
        ).json()
        base = f"/api/v1/organizations/{org['id']}/projects/{proj['id']}"

        # Populate realistic records
        for i in range(25):
            client.post(
                f"{base}/tasks",
                json={"title": f"Task {i}: replay shard benchmark", "priority": "medium"},
                headers=headers,
            )
        doc = client.post(
            f"{base}/documents",
            files={
                "file": (
                    "bench.md",
                    b"PulseBridge Telemetry Gateway validates HMAC-SHA256 signatures and enforces 500-event replay flush batches.",
                    "text/markdown",
                )
            },
            data={"title": "Benchmark Architecture"},
            headers=headers,
        ).json()
        sources = client.get(f"{base}/knowledge/sources", headers=headers).json()
        doc_source = next(s for s in sources if "Benchmark Architecture" in s["title"])

        # Measure per-operation latency & SQL statement count
        results: dict[str, dict[str, float | int]] = {}

        def _run_with_qcount(label: str, fn, iterations: int = 20) -> None:
            nonlocal query_count
            query_count = 0
            stats = _measure(fn, iterations=iterations)
            results[label] = {
                **stats,
                "avg_sql_queries": round(query_count / iterations, 2),
            }

        _run_with_qcount(
            "health",
            lambda: assert_ok(client.get("/api/v1/health")),
        )
        _run_with_qcount(
            "overview",
            lambda: assert_ok(client.get(f"{base}/overview", headers=headers)),
        )
        _run_with_qcount(
            "list_tasks_25",
            lambda: assert_ok(client.get(f"{base}/tasks", headers=headers)),
        )
        _run_with_qcount(
            "knowledge_search",
            lambda: assert_ok(client.get(f"{base}/knowledge/search?q=HMAC", headers=headers)),
        )
        _run_with_qcount(
            "knowledge_extract_mock",
            lambda: assert_ok(
                client.post(
                    f"{base}/knowledge/extract",
                    json={"source_id": doc_source["id"]},
                    headers=headers,
                ),
                expected=201,
            ),
            iterations=10,
        )
        _run_with_qcount(
            "assistant_ask_mock",
            lambda: assert_ok(
                client.post(
                    f"{base}/assistant/ask",
                    json={"question": "How are HMAC signatures validated?"},
                    headers=headers,
                ),
                expected=201,
            ),
            iterations=10,
        )
        _run_with_qcount(
            "handover_create",
            lambda: assert_ok(
                client.post(
                    f"{base}/handovers",
                    json={"departing_user_id": login["user_id"], "title": "Bench Handover"},
                    headers=headers,
                ),
                expected=201,
            ),
            iterations=10,
        )
        _run_with_qcount(
            "document_download",
            lambda: assert_ok(client.get(f"{base}/documents/{doc['id']}/download", headers=headers)),
        )

        # Measure built frontend dist sizes if present
        dist_dir = REPO_ROOT / "frontend" / "dist"
        bundle_info: dict[str, int] = {}
        if dist_dir.is_dir():
            for p in dist_dir.rglob("*"):
                if p.is_file():
                    bundle_info[p.relative_to(dist_dir).as_posix()] = p.stat().st_size

        print(json.dumps({"benchmarks": results, "frontend_dist_bytes": bundle_info}, indent=2))
        app.state.engine.dispose()


def assert_ok(resp, expected: int = 200) -> None:
    if resp.status_code != expected:
        raise AssertionError(f"Expected {expected}, got {resp.status_code}: {resp.text}")


if __name__ == "__main__":
    main()
