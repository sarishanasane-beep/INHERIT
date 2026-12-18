"""Tests for AI provider reliability, General AI vs Project Intelligence modes, and conversation management."""

from __future__ import annotations

import json
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.ai.assistant.schemas import AssistantStructuredAnswer
from backend.app.ai.providers.base import AIProviderError, AIRequest
from backend.app.ai.providers.bharatcode_dev import BharatCodeDevProvider, extract_valid_json_payload
from backend.app.core.config import Settings
from backend.app.main import create_app


def _dev_bharatcode_settings() -> Settings:
    return Settings(
        inherit_env="test",
        database_url="sqlite:///./test_unused.db",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-with-sufficient-length-123456",
        ai_provider_mode="dev_bharatcode",
        allow_dev_ai_provider=True,
        bharatcode_api_key="dummy-key-never-logged",
        bharatcode_base_url="https://bharatcode.example.test/v1",
        bharatcode_model="glm-5.3-flash",
    )


def _setup_client_and_project(tmp_path) -> tuple[TestClient, dict[str, str], dict[str, str], str, str]:
    db_path = tmp_path / "assistant_modes.db"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_path}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-with-sufficient-length-123456",
        local_storage_root=str(tmp_path / "storage"),
        ai_provider_mode="mock",
    )
    app = create_app(settings=settings, init_sqlite_schema=True)
    client = TestClient(app)

    lead_tok = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "lead@modes.test", "display_name": "Lead"},
    ).json()["access_token"]
    peer_login = client.post(
        "/api/v1/auth/dev-login",
        json={"email": "peer@modes.test", "display_name": "Peer"},
    ).json()
    peer_tok = peer_login["access_token"]
    peer_id = peer_login["user_id"]
    lead_hdr = {"Authorization": f"Bearer {lead_tok}"}
    peer_hdr = {"Authorization": f"Bearer {peer_tok}"}

    org = client.post(
        "/api/v1/organizations",
        json={"name": "Modes Org", "slug": "modes-org"},
        headers=lead_hdr,
    ).json()
    org_id = org["id"]
    org_member_resp = client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"email": "peer@modes.test", "role": "org_member"},
        headers=lead_hdr,
    )
    assert org_member_resp.status_code in {200, 201}, org_member_resp.text
    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={"name": "Modes Project", "slug": "modes-proj", "description": "Test"},
        headers=lead_hdr,
    ).json()
    proj_id = proj["id"]
    add_proj_member = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": peer_id, "role": "member"},
        headers=lead_hdr,
    )
    assert add_proj_member.status_code in {200, 201}, add_proj_member.text
    return client, lead_hdr, peer_hdr, org_id, proj_id


@pytest.mark.anyio
async def test_bharatcode_structured_output_handles_valid_and_fenced_json():
    provider = BharatCodeDevProvider(_dev_bharatcode_settings())
    payload = {
        "answer": "FastAPI is used for the backend.",
        "claims": [
            {
                "claim_text": "FastAPI backend",
                "support_classification": "directly_supported",
                "evidence_ids": ["ev_1"],
                "citation_record_ids": [],
                "semantic_support_assessed": False,
            }
        ],
        "cited_evidence_ids": ["ev_1"],
        "uncertainty_classification": "directly_supported",
        "abstained": False,
        "abstention_reason": None,
        "follow_up_questions": [],
    }
    fenced_body = f"```json\n{json.dumps(payload)}\n```"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"x-request-id": "req-ok-123"},
            json={
                "choices": [{"message": {"content": fenced_body}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        )

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient

    class PatchedAsyncClient(orig_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    req = AIRequest(system_prompt="sys", user_prompt="usr")
    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", PatchedAsyncClient):
        result = await provider.generate_structured(req, AssistantStructuredAnswer)
    assert result.answer == "FastAPI is used for the backend."
    assert result.cited_evidence_ids == ["ev_1"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status_code", "response_json", "expected_substr"),
    [
        (
            200,
            {"choices": [{"message": {"content": "not json prose"}, "finish_reason": "stop"}]},
            "malformed JSON",
        ),
        (
            200,
            {"choices": [{"message": {"content": "   "}, "finish_reason": "stop"}]},
            "empty output",
        ),
        (
            200,
            {"choices": [{"message": {"content": '{"answer": "cut'}, "finish_reason": "length"}]},
            "finish_reason=length",
        ),
        (
            200,
            {
                "choices": [
                    {
                        "message": {"content": "", "tool_calls": [{"id": "tc_1"}]},
                        "finish_reason": "tool_calls",
                    }
                ]
            },
            "incomplete tool calls",
        ),
        (
            200,
            {"choices": [{"message": {"content": '{"cited_evidence_ids": []}'}, "finish_reason": "stop"}]},
            "fields: answer",
        ),
        (
            429,
            {"error": {"message": "rate limited"}},
            "rate limit exceeded",
        ),
    ],
)
async def test_bharatcode_provider_failures_preserve_request_id_and_bound_retries(
    status_code: int, response_json: dict, expected_substr: str
):
    provider = BharatCodeDevProvider(_dev_bharatcode_settings())
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            status_code,
            headers={"x-request-id": "req-fail-999"},
            json=response_json,
        )

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient

    class PatchedAsyncClient(orig_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    req = AIRequest(system_prompt="sys", user_prompt="usr")
    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", PatchedAsyncClient):
        with pytest.raises(AIProviderError) as exc_info:
            await provider.generate_structured(req, AssistantStructuredAnswer)

    assert expected_substr in str(exc_info.value)
    assert "req-fail-999" in str(exc_info.value)
    assert calls <= 2


@pytest.mark.anyio
async def test_bharatcode_timeout_retries_once_and_fails_safely():
    provider = BharatCodeDevProvider(_dev_bharatcode_settings())
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient

    class PatchedAsyncClient(orig_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    req = AIRequest(system_prompt="sys", user_prompt="usr")
    with patch("backend.app.ai.providers.bharatcode_dev.httpx.AsyncClient", PatchedAsyncClient):
        with pytest.raises(AIProviderError, match="network failure"):
            await provider.generate(req)
    assert calls == 2


def test_extract_valid_json_payload_rejects_prose():
    with pytest.raises(json.JSONDecodeError):
        extract_valid_json_payload("Here is some prose without JSON.")


def test_general_ai_mode_multi_turn_no_project_leakage_and_mode_lock(tmp_path):
    client, lead_hdr, peer_hdr, org_id, proj_id = _setup_client_and_project(tmp_path)
    base = f"/api/v1/organizations/{org_id}/projects/{proj_id}"

    # Create a secret/project decision that General AI must NEVER retrieve or leak
    client.post(
        f"{base}/decisions",
        json={
            "title": "TopSecretProjectCode",
            "context": "Internal",
            "problem": "Need db",
            "alternatives": ["A"],
            "chosen_solution": "SECRET_TOKEN_XYZ_987",
            "rationale": "Internal only",
            "consequences": "None",
        },
        headers=lead_hdr,
    )

    with patch("backend.app.ai.assistant.orchestrator.build_evidence_pack") as mock_pack:
        r1 = client.post(
            f"{base}/assistant/ask",
            json={
                "question": "Explain PostgreSQL RLS in simple terms",
                "mode": "general",
                "idempotency_key": "gen-1",
            },
            headers=lead_hdr,
        )
        assert r1.status_code == 201, r1.text
        d1 = r1.json()
        assert d1["mode"] == "general"
        assert d1["abstained"] is False
        assert d1["citations"] == []
        assert "SECRET_TOKEN_XYZ_987" not in d1["answer"]
        mock_pack.assert_not_called()

        # Multi-turn follow-up in same general conversation
        convo_id = d1["conversation_id"]
        r2 = client.post(
            f"{base}/assistant/ask",
            json={
                "question": "Give me a quick SQL example",
                "conversation_id": convo_id,
                "mode": "general",
                "idempotency_key": "gen-2",
            },
            headers=lead_hdr,
        )
        assert r2.status_code == 201
        assert "Following up on our conversation" in r2.json()["answer"]
        mock_pack.assert_not_called()

        # Idempotent replay
        r2_replay = client.post(
            f"{base}/assistant/ask",
            json={
                "question": "Give me a quick SQL example",
                "conversation_id": convo_id,
                "mode": "general",
                "idempotency_key": "gen-2",
            },
            headers=lead_hdr,
        )
        assert r2_replay.status_code == 201
        assert r2_replay.json()["idempotent_replay"] is True

        # Cannot silently switch mode mid-conversation
        switch_resp = client.post(
            f"{base}/assistant/ask",
            json={
                "question": "Now check project decisions",
                "conversation_id": convo_id,
                "mode": "project_intelligence",
            },
            headers=lead_hdr,
        )
        assert switch_resp.status_code == 422

        # General AI messages cannot be shared into verified project continuity ledger
        share_resp = client.post(
            f"{base}/assistant/messages/{d1['message_id']}/share",
            headers=lead_hdr,
        )
        assert share_resp.status_code == 422

        # Peer cannot rename, delete, or read Lead's private conversation
        assert (
            client.patch(
                f"{base}/assistant/conversations/{convo_id}",
                json={"title": "Hijacked"},
                headers=peer_hdr,
            ).status_code
            == 404
        )
        assert (
            client.delete(
                f"{base}/assistant/conversations/{convo_id}",
                headers=peer_hdr,
            ).status_code
            == 404
        )

        # Owner can rename and delete their conversation
        renamed = client.patch(
            f"{base}/assistant/conversations/{convo_id}",
            json={"title": "PostgreSQL RLS Guide"},
            headers=lead_hdr,
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "PostgreSQL RLS Guide"
        assert renamed.json()["mode"] == "general"

        deleted = client.delete(
            f"{base}/assistant/conversations/{convo_id}",
            headers=lead_hdr,
        )
        assert deleted.status_code == 204
        assert client.get(f"{base}/assistant/conversations", headers=lead_hdr).json() == []


def test_edit_and_resend_and_regenerate_history_and_permissions(tmp_path):
    client, lead_hdr, peer_hdr, org_id, proj_id = _setup_client_and_project(tmp_path)
    base = f"/api/v1/organizations/{org_id}/projects/{proj_id}"

    # Turn 1
    t1 = client.post(
        f"{base}/assistant/ask",
        json={"question": "Turn 1 question", "mode": "general", "idempotency_key": "t1"},
        headers=lead_hdr,
    ).json()
    convo_id = t1["conversation_id"]

    # Turn 2
    t2 = client.post(
        f"{base}/assistant/ask",
        json={
            "question": "Turn 2 question",
            "conversation_id": convo_id,
            "mode": "general",
            "idempotency_key": "t2",
        },
        headers=lead_hdr,
    ).json()

    msgs = client.get(f"{base}/conversations/{convo_id}/messages", headers=lead_hdr).json()
    assert len(msgs) == 4
    m1_user, m1_asst, m2_user, m2_asst = msgs

    # Peer cannot edit or regenerate Lead's private messages
    assert (
        client.post(
            f"{base}/assistant/conversations/{convo_id}/messages/{m2_user['id']}/edit",
            json={"question": "Hijack edit"},
            headers=peer_hdr,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{base}/assistant/conversations/{convo_id}/messages/{m2_asst['id']}/regenerate",
            json={},
            headers=peer_hdr,
        ).status_code
        == 404
    )

    # Edit latest user message (Turn 2)
    edit_latest = client.post(
        f"{base}/assistant/conversations/{convo_id}/messages/{m2_user['id']}/edit",
        json={"question": "Turn 2 edited", "idempotency_key": "edit-2"},
        headers=lead_hdr,
    )
    assert edit_latest.status_code == 201, edit_latest.text
    assert "Turn 2 edited" in edit_latest.json()["answer"]

    # Repeated edit request with same idempotency_key replays cleanly
    edit_replay = client.post(
        f"{base}/assistant/conversations/{convo_id}/messages/{m2_user['id']}/edit",
        json={"question": "Turn 2 edited", "idempotency_key": "edit-2"},
        headers=lead_hdr,
    )
    assert edit_replay.status_code == 201
    assert edit_replay.json()["idempotent_replay"] is True

    # Default message list hides superseded Turn 2, keeps Turn 1 + edited Turn 2 (4 active messages)
    active_after_latest_edit = client.get(
        f"{base}/conversations/{convo_id}/messages", headers=lead_hdr
    ).json()
    assert len(active_after_latest_edit) == 4
    assert [m["content"] for m in active_after_latest_edit if m["role"] == "user"] == [
        "Turn 1 question",
        "Turn 2 edited",
    ]
    # Audit trail preserves all historical messages when include_superseded=true
    all_audit = client.get(
        f"{base}/conversations/{convo_id}/messages?include_superseded=true",
        headers=lead_hdr,
    ).json()
    assert len(all_audit) == 6

    # Regenerate latest assistant response
    latest_asst_id = active_after_latest_edit[-1]["id"]
    regen = client.post(
        f"{base}/assistant/conversations/{convo_id}/messages/{latest_asst_id}/regenerate",
        json={"idempotency_key": "regen-1"},
        headers=lead_hdr,
    )
    assert regen.status_code == 201
    regen_replay = client.post(
        f"{base}/assistant/conversations/{convo_id}/messages/{latest_asst_id}/regenerate",
        json={"idempotency_key": "regen-1"},
        headers=lead_hdr,
    )
    assert regen_replay.status_code == 201
    assert regen_replay.json()["idempotent_replay"] is True

    active_after_regen = client.get(
        f"{base}/conversations/{convo_id}/messages", headers=lead_hdr
    ).json()
    assert len(active_after_regen) == 4
    assert active_after_regen[-1]["id"] != latest_asst_id

    # Edit earlier message (Turn 1) -> supersedes Turn 1 AND Turn 2!
    edit_earlier = client.post(
        f"{base}/assistant/conversations/{convo_id}/messages/{m1_user['id']}/edit",
        json={"question": "Turn 1 fresh branch", "idempotency_key": "edit-1"},
        headers=lead_hdr,
    )
    assert edit_earlier.status_code == 201
    active_after_early_edit = client.get(
        f"{base}/conversations/{convo_id}/messages", headers=lead_hdr
    ).json()
    assert len(active_after_early_edit) == 2
    assert active_after_early_edit[0]["content"] == "Turn 1 fresh branch"
    assert "Turn 1 fresh branch" in active_after_early_edit[1]["content"]
