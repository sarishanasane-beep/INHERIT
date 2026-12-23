"""Part 20.1: Tests for AI provider failure classification, sanitized logging, retry boundaries, and assistant flows."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.ai.assistant.schemas import AssistantStructuredAnswer
from backend.app.ai.providers.base import AIProviderError, AIRequest
from backend.app.ai.providers.bharatcode_dev import BharatCodeDevProvider
from backend.app.core.config import Settings
from backend.app.main import create_app


def _bharatcode_settings(tmp_path: Path) -> Settings:
    return Settings(
        inherit_env="test",
        database_url=f"sqlite:///{tmp_path / 'provider_resilience.db'}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-with-sufficient-length-123456",
        local_storage_root=str(tmp_path / "storage"),
        ai_provider_mode="dev_bharatcode",
        allow_dev_ai_provider=True,
        bharatcode_api_key="bc-secret-key-must-never-appear-in-logs",
        bharatcode_base_url="https://bharatcode.example.test/api/model/v1",
        bharatcode_model="glm-5.3-flash",
    )


def _mock_async_client(handler):
    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            return handler(url, headers, json)

    return _FakeClient


def test_503_model_unavailable_does_not_retry_and_preserves_codes(tmp_path: Path) -> None:
    provider = BharatCodeDevProvider(_bharatcode_settings(tmp_path))
    calls = 0

    def _handler(_url, _headers, _body):
        nonlocal calls
        calls += 1
        return httpx.Response(
            503,
            headers={"x-request-id": "req-503-unavail"},
            json={"error": {"message": "Model unavailable.", "type": "service_unavailable", "code": "model_unavailable"}},
        )

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_handler)):
        with pytest.raises(AIProviderError) as exc_info:
            asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="hello")))

    assert calls == 1  # No redundant retry for permanent model_unavailable
    err = exc_info.value
    assert err.error_category == "model_unavailable"
    assert err.status_code == 503
    assert err.upstream_error_code == "model_unavailable"
    assert err.request_id == "req-503-unavail"
    assert "glm-5.3-flash" in (err.user_message or "")
    assert "bc-secret-key" not in str(err)


def test_401_and_403_auth_errors_classified_and_not_retried(tmp_path: Path) -> None:
    provider = BharatCodeDevProvider(_bharatcode_settings(tmp_path))

    for status, expected_cat in [(401, "auth_failed"), (403, "access_denied")]:
        calls = 0

        def _handler(_url, _headers, _body, st=status):
            nonlocal calls
            calls += 1
            return httpx.Response(
                st,
                headers={"x-request-id": f"req-{st}"},
                json={"error": {"code": "invalid_api_key" if st == 401 else "forbidden"}},
            )

        with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_handler)):
            with pytest.raises(AIProviderError) as exc_info:
                asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="hello")))

        assert calls == 1
        assert exc_info.value.error_category == expected_cat
        assert exc_info.value.status_code == status
        assert exc_info.value.request_id == f"req-{status}"
        assert "bc-secret-key" not in str(exc_info.value)


def test_429_rate_limit_retries_once_and_classifies(tmp_path: Path) -> None:
    provider = BharatCodeDevProvider(_bharatcode_settings(tmp_path))
    calls = 0

    def _handler(_url, _headers, _body):
        nonlocal calls
        calls += 1
        return httpx.Response(
            429,
            headers={"x-request-id": "req-429"},
            json={"error": {"code": "rate_limit_exceeded"}},
        )

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_handler)):
        with pytest.raises(AIProviderError) as exc_info:
            asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="hello")))

    assert calls == 2
    assert exc_info.value.error_category == "rate_limited"
    assert exc_info.value.status_code == 429
    assert exc_info.value.upstream_error_code == "rate_limit_exceeded"
    assert exc_info.value.request_id == "req-429"


def test_network_timeout_and_invalid_json_classification(tmp_path: Path) -> None:
    provider = BharatCodeDevProvider(_bharatcode_settings(tmp_path))
    timeout_calls = 0

    def _timeout_handler(_url, _headers, _body):
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("timed out")

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_timeout_handler)):
        with pytest.raises(AIProviderError) as exc_info:
            asyncio.run(provider.generate(AIRequest(system_prompt="sys", user_prompt="hello")))

    assert timeout_calls == 2
    assert exc_info.value.error_category == "timeout"

    def _bad_json_handler(_url, _headers, _body):
        return httpx.Response(
            200,
            headers={"x-request-id": "req-bad-json"},
            json={"choices": [{"message": {"content": "not valid json {"}, "finish_reason": "stop"}]},
        )

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_bad_json_handler)):
        with pytest.raises(AIProviderError) as json_exc:
            asyncio.run(
                provider.generate_structured(
                    AIRequest(system_prompt="sys", user_prompt="hello"),
                    AssistantStructuredAnswer,
                )
            )

    assert json_exc.value.error_category == "invalid_response"
    assert json_exc.value.request_id == "req-bad-json"


def test_assistant_ask_logs_sanitized_503_and_handles_success_modes(tmp_path: Path, caplog) -> None:
    settings = _bharatcode_settings(tmp_path)
    app = create_app(settings=settings, init_sqlite_schema=True)
    client = TestClient(app)

    tok = client.post("/api/v1/auth/dev-login", json={"email": "res@example.com", "display_name": "Res"}).json()["access_token"]
    hdrs = {"Authorization": f"Bearer {tok}"}
    org_id = client.post("/api/v1/organizations", headers=hdrs, json={"name": "ResOrg", "slug": "res-org"}).json()["id"]
    proj_id = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers=hdrs,
        json={"name": "ResProj", "slug": "res-proj", "description": "Resilience"},
    ).json()["id"]

    # 1. Upstream 503 model_unavailable -> sanitized log + useful 503 detail, no secret/prompt leaked
    def _unavail(_url, _headers, _body):
        return httpx.Response(
            503,
            headers={"x-request-id": "req-up-503"},
            json={"error": {"message": "Model unavailable.", "code": "model_unavailable"}},
        )

    caplog.set_level(logging.WARNING, logger="inherit.assistant")
    with (
        patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_unavail)),
        patch("backend.app.ai.assistant.orchestrator.logger.warning") as mock_warn,
    ):
        resp_503 = client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
            headers=hdrs,
            json={"question": "SECRET_USER_PROMPT_XYZ", "mode": "general"},
        )
    assert resp_503.status_code == 503
    assert "model_unavailable" in resp_503.text
    assert "bc-secret-key" not in resp_503.text
    assert "bc-secret-key" not in caplog.text
    assert "SECRET_USER_PROMPT_XYZ" not in caplog.text
    assert mock_warn.called
    warn_args, warn_kwargs = mock_warn.call_args
    assert warn_args[0] == "ai_provider_failed"
    assert "bc-secret-key" not in str(warn_kwargs)
    assert "SECRET_USER_PROMPT_XYZ" not in str(warn_kwargs)

    # 2. Successful General AI response
    def _ok_general(_url, _headers, _body):
        return httpx.Response(
            200,
            headers={"x-request-id": "req-gen-ok"},
            json={
                "choices": [{"message": {"content": "Here is a helpful general answer."}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8},
            },
        )

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_ok_general)):
        resp_gen = client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
            headers=hdrs,
            json={"question": "Explain Python async.", "mode": "general"},
        )
    assert resp_gen.status_code == 201, resp_gen.text
    assert resp_gen.json()["answer"] == "Here is a helpful general answer."

    # 3. Successful structured Project Intelligence response (with permitted project decision)
    dec_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/decisions",
        headers=hdrs,
        json={
            "title": "PostgreSQL Deployment",
            "context": "Backend database",
            "problem": "Need multi-tenant RLS",
            "chosen_solution": "PostgreSQL 16 with FORCE RLS",
            "rationale": "Strong tenant isolation",
            "status": "accepted",
        },
    )
    assert dec_resp.status_code == 201, dec_resp.text

    def _ok_project(_url, _headers, body):
        # Extract evidence ID from the prompt so validator accepts the citation
        import re
        m = re.search(r"\[(ev_\d+)\s*\|", body["messages"][1]["content"])
        ev_id = m.group(1) if m else "ev_1"
        payload = json.dumps(
            {
                "answer": f"The project uses PostgreSQL 16 with FORCE RLS [{ev_id}].",
                "claims": [
                    {
                        "claim_text": "The project uses PostgreSQL 16 with FORCE RLS.",
                        "evidence_ids": [ev_id],
                        "support_classification": "directly_supported",
                    }
                ],
                "cited_evidence_ids": [ev_id],
                "uncertainty_classification": "directly_supported",
            }
        )
        return httpx.Response(
            200,
            headers={"x-request-id": "req-proj-ok"},
            json={
                "choices": [{"message": {"content": payload}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 25, "completion_tokens": 18},
            },
        )

    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", _mock_async_client(_ok_project)):
        resp_proj = client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
            headers=hdrs,
            json={"question": "What is our deployment architecture?", "mode": "project_intelligence"},
        )
    assert resp_proj.status_code == 201, resp_proj.text
    assert "PostgreSQL 16" in resp_proj.json()["answer"]
