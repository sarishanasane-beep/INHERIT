"""Deterministic 12-category evaluation benchmark, AI provider contracts, and knowledge lifecycle tests."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.ai.evaluation import run_known_answer_benchmark
from backend.app.ai.providers.base import AIProviderError, AIProviderNotConfiguredError, AIRequest
from backend.app.ai.providers.bharatcode_dev import BharatCodeDevProvider
from backend.app.ai.providers.factory import build_ai_provider
from backend.app.ai.schemas import ClaimType, ExtractedClaim
from backend.app.core.config import Settings
from backend.app.main import create_app


def _make_app_client(tmp_path: Path):
    db_file = tmp_path / "bench_api.db"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="benchmark-api-secret-key-at-least-32bytes",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app)


def test_known_answer_12_category_benchmark(tmp_path: Path) -> None:
    """All 12 deterministic knowledge evaluation categories must pass without claiming semantic proof."""
    report = run_known_answer_benchmark(tmp_path)
    assert report.semantic_support_proven is False
    assert len(report.categories) == 12
    for cat in report.categories:
        assert cat.passed == cat.total, f"Benchmark category failed: {cat}"
    assert report.passed_cases == report.total_cases == 12


def test_contradictions_human_review_supersession_and_derived_interpretations(tmp_path: Path) -> None:
    """Verify live API contradiction linking, human review boundaries, supersession, and DerivedClaim creation."""
    app, client = _make_app_client(tmp_path)
    lead = client.post("/api/v1/auth/dev-login", json={"email": "lead@k.com", "display_name": "Lead"}).json()
    mem = client.post("/api/v1/auth/dev-login", json={"email": "mem@k.com", "display_name": "Member"}).json()
    hl = {"Authorization": f"Bearer {lead['access_token']}"}
    hm = {"Authorization": f"Bearer {mem['access_token']}"}

    org = client.post("/api/v1/organizations", json={"name": "K Org", "slug": "k-org"}, headers=hl).json()
    client.post(f"/api/v1/organizations/{org['id']}/members", json={"email": "mem@k.com"}, headers=hl)
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "K Proj", "slug": "k-proj"},
        headers=hl,
    ).json()
    client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/members",
        json={"user_id": mem["user_id"], "role": "member"},
        headers=hl,
    )
    base = f"/api/v1/organizations/{org['id']}/projects/{proj['id']}"

    # Upload two contradicting parameter specs -> extraction links them cleanly as contradicted
    d1 = client.post(
        f"{base}/documents",
        files={"file": ("doc1.md", b"BATCH_MAX_SIZE = 500 for telemetry worker.", "text/markdown")},
        data={"auto_extract": "true"},
        headers=hl,
    )
    d2 = client.post(
        f"{base}/documents",
        files={"file": ("doc2.md", b"BATCH_MAX_SIZE = 2000 according to legacy note.", "text/markdown")},
        data={"auto_extract": "true"},
        headers=hl,
    )
    assert d1.status_code == 201 and d2.status_code == 201

    facts = client.get(f"{base}/knowledge/facts", headers=hl).json()
    contradicted = [f for f in facts if f["validation_status"] == "contradicted"]
    assert len(contradicted) == 2
    assert len(contradicted[0]["contradicts_fact_ids"]) == 1
    assert contradicted[0]["contradicts_fact_ids"][0] == contradicted[1]["id"]

    # Member can create a DerivedClaim interpretation, guaranteed NOT verified_against_source
    src_id = contradicted[0]["source_ids"][0]
    drv = client.post(
        f"{base}/knowledge/interpretations",
        json={
            "claim": "Conflicting BATCH_MAX_SIZE values indicate configuration drift risk.",
            "claim_type": ClaimType.RISK.value,
            "supporting_fact_ids": [contradicted[0]["id"]],
            "supporting_source_ids": [src_id],
            "derivation_description": "Derived from doc1.md vs doc2.md mismatch.",
        },
        headers=hm,
    )
    assert drv.status_code == 201, drv.text
    drv_data = drv.json()
    assert drv_data["origin"] == "ai_generated_interpretation"
    assert drv_data["validation_status"] != "verified_against_source"

    # Confirming human review on AI interpretation keeps validation_status non-verified
    rev_drv = client.post(
        f"{base}/knowledge/facts/{drv_data['id']}/review",
        json={"action": "confirm_human_reviewed", "notes": "Reviewed interpretation."},
        headers=hl,
    )
    assert rev_drv.status_code == 200
    assert rev_drv.json()["review_status"] == "human_reviewed"
    assert rev_drv.json()["semantic_support_assessed"] is False

    # Member cannot supersede directly (admin role required -> 403), owner supersedes cleanly -> preserves history
    assert (
        client.post(
            f"{base}/knowledge/facts/{contradicted[1]['id']}/review",
            json={"action": "supersede", "replacement_claim_text": "BATCH_MAX_SIZE = 500 confirmed."},
            headers=hm,
        ).status_code
        == 403
    )
    sup = client.post(
        f"{base}/knowledge/facts/{contradicted[1]['id']}/review",
        json={"action": "supersede", "replacement_claim_text": "BATCH_MAX_SIZE = 500 confirmed."},
        headers=hl,
    )
    assert sup.status_code == 200
    new_fact_id = sup.json()["id"]
    all_facts = client.get(f"{base}/knowledge/facts", headers=hl).json()
    old_row = next(f for f in all_facts if f["id"] == contradicted[1]["id"])
    assert old_row["validation_status"] == "superseded"
    assert old_row["superseded_by_id"] == new_fact_id
    # Superseded fact is excluded from search
    assert all(
        hit["record_id"] != contradicted[1]["id"]
        for hit in client.get(f"{base}/knowledge/search?q=legacy+note+2000", headers=hl).json()
    )
    app.state.engine.dispose()


def test_bharatcode_dev_provider_contract_and_failure_guards(monkeypatch) -> None:
    """Verify BharatCode dev adapter stays gated off in staging/prod and fails safely on HTTP/JSON errors."""
    # Disabled in staging/production or without ALLOW_DEV_AI_PROVIDER
    with pytest.raises(AIProviderNotConfiguredError):
        BharatCodeDevProvider(Settings(_env_file=None, inherit_env="staging", allow_dev_ai_provider=True))
    with pytest.raises(AIProviderNotConfiguredError):
        BharatCodeDevProvider(Settings(_env_file=None, inherit_env="development", allow_dev_ai_provider=False))
    with pytest.raises(AIProviderNotConfiguredError):
        BharatCodeDevProvider(Settings(_env_file=None, inherit_env="development", allow_dev_ai_provider=True))

    # Staging factory never silently selects MockAIProvider unless explicit opt-in
    with pytest.raises(RuntimeError, match="MockAIProvider cannot silently run in staging"):
        build_ai_provider(Settings(_env_file=None, inherit_env="staging", ai_provider_mode="mock"))

    cfg = Settings(
        inherit_env="test",
        ai_provider_mode="dev_bharatcode",
        allow_dev_ai_provider=True,
        bharatcode_api_key="dev-placeholder-only",
        bharatcode_base_url="https://example.invalid/v1",
        bharatcode_model="test-model",
    )
    provider = BharatCodeDevProvider(cfg)

    class _MockAsyncClient:
        def __init__(self, handler):
            self._handler = handler

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            return self._handler()

    # HTTP 401 fail-closed
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **_kw: _MockAsyncClient(lambda: httpx.Response(401, json={"error": "unauthorized"})),
    )
    with pytest.raises(AIProviderError, match="authentication failed"):
        asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="usr")))

    # Malformed non-JSON structured response rejected safely after bounded retry
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **_kw: _MockAsyncClient(
            lambda: httpx.Response(
                200,
                json={"choices": [{"message": {"content": "not valid json"}, "finish_reason": "stop"}]},
            )
        ),
    )
    with pytest.raises(AIProviderError, match="valid structured output"):
        asyncio.run(
            provider.generate_structured(
                AIRequest(system_prompt="sys", user_prompt="usr"),
                ExtractedClaim,
            )
        )

    # HTTP 403 captures x-request-id
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **_kw: _MockAsyncClient(
            lambda: httpx.Response(403, headers={"x-request-id": "req-403-xyz"}, json={"error": "forbidden"})
        ),
    )
    with pytest.raises(AIProviderError, match="request_id=req-403-xyz"):
        asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="usr")))

    # HTTP 410 retired_model handled explicitly with x-request-id
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **_kw: _MockAsyncClient(
            lambda: httpx.Response(410, headers={"x-request-id": "req-410-abc"}, json={"error": "retired_model"})
        ),
    )
    with pytest.raises(AIProviderError, match=r"410 retired_model.*req-410-abc"):
        asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="usr")))

    # Missing usage preserves None token counts and partial output on finish_reason="length"
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **_kw: _MockAsyncClient(
            lambda: httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"partial": '}, "finish_reason": "length"}]},
            )
        ),
    )
    partial_resp = asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="usr")))
    assert partial_resp.content == '{"partial": '
    assert partial_resp.finish_reason == "length"
    assert partial_resp.input_tokens is None
    assert partial_resp.output_tokens is None

    # generate_structured must NOT retry when finish_reason == "length"
    calls = 0

    def _length_once():
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"partial": '}, "finish_reason": "length"}]},
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kw: _MockAsyncClient(_length_once))
    with pytest.raises(AIProviderError, match="output budget exhausted"):
        asyncio.run(
            provider.generate_structured(
                AIRequest(system_prompt="sys", user_prompt="usr"),
                ExtractedClaim,
            )
        )
    assert calls == 1
