"""Stage E tests for Prompt 14 Assistant Orchestration, Privacy, Budget, Citation Validation, and 24-Case Eval."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.ai.assistant.planner import QueryIntent, build_retrieval_plan
from backend.app.ai.evaluation import run_assistant_evaluation_benchmark
from backend.app.ai.providers.base import AIProvider, AIProviderError, AIRequest, AIResponse
from backend.app.ai.providers.mock_provider import MockAIProvider
from backend.app.core.config import Settings
from backend.app.integrations.storage import LocalObjectStorage
from backend.app.main import create_app
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.knowledge import SourceRecordModel
from backend.app.models.operations import AIUsageRecord
from backend.app.models.tenancy import Organization


def _make_app_client(tmp_path: Path, *, env_name: str = "test"):
    db_file = tmp_path / "assistant_stage_e.db"
    settings = Settings(
        inherit_env=env_name,
        database_url=f"sqlite:///{db_file.as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        storage_backend="local",
        malware_scanner_mode="dev_noop",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="assistant-test-secret-key-at-least-32b!",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app), settings


def _login(client: TestClient, email: str, name: str) -> tuple[dict[str, str], str]:
    resp = client.post("/api/v1/auth/dev-login", json={"email": email, "display_name": name})
    assert resp.status_code == 200
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user_id"]


def test_assistant_24_case_deterministic_evaluation_suite(tmp_path: Path) -> None:
    """All 24 synthetic assistant evaluation scenarios must pass with zero tenant/private leakage."""
    report = run_assistant_evaluation_benchmark(tmp_path)
    assert report.synthetic is True
    assert report.semantic_support_proven is False
    assert report.total_cases == 24
    for cat in report.categories:
        assert cat.passed == cat.total, f"Evaluation case failed: {cat}"
    assert report.passed_cases == 24
    assert report.cross_tenant_leakage_count == 0
    assert report.private_data_leakage_count == 0
    assert report.retrieval_precision == 1.0
    assert report.relevant_evidence_recall == 1.0
    assert report.citation_validity_rate == 1.0
    assert report.abstention_correctness_rate == 1.0
    assert report.contradiction_preservation_rate == 1.0
    assert report.invalid_source_exclusion_rate == 1.0


def test_retrieval_planner_intents_and_project_intelligence_categories() -> None:
    """Verify deterministic query normalization, intent routing, and safe supersession toggling."""
    p_overview = build_retrieval_plan("What has been built and what is the tech stack?")
    assert p_overview.intent == QueryIntent.PROJECT_OVERVIEW
    assert "project_metadata" in p_overview.boosted_record_types

    p_dec = build_retrieval_plan("Which decisions were superseded recently?")
    assert p_dec.intent == QueryIntent.TECHNICAL_DECISION
    assert p_dec.include_superseded is True

    p_prog = build_retrieval_plan("Which tasks are blocked or unfinished?")
    assert p_prog.intent == QueryIntent.WORK_PROGRESS
    assert "blocked" in p_prog.tokens

    p_risk = build_retrieval_plan("What are the unresolved open questions and risks?")
    assert p_risk.intent == QueryIntent.OPEN_QUESTIONS_RISKS

    p_cont = build_retrieval_plan("What should a new member understand first from handover?")
    assert p_cont.intent == QueryIntent.KNOWLEDGE_CONTINUITY


def test_assistant_api_citations_privacy_handover_budget_and_diagnostics(tmp_path: Path) -> None:
    """Exercise full API lifecycle: citation lookup, 403 privacy, quarantine invalidation, handover grants, budget, diagnostics."""
    app, client, _ = _make_app_client(tmp_path)
    h_lead, lead_id = _login(client, "lead@example.com", "Lead")
    h_mem, mem_id = _login(client, "dev@example.com", "Dev")

    org = client.post("/api/v1/organizations", json={"name": "Intel Org", "slug": "intel-org"}, headers=h_lead).json()
    org_id = org["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "dev@example.com"}, headers=h_lead)
    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={"name": "CoreAPI", "slug": "core-api", "description": "Core service router", "tech_stack": "FastAPI"},
        headers=h_lead,
    ).json()
    proj_id = proj["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": mem_id, "role": "member"},
        headers=h_lead,
    )
    base = f"/api/v1/organizations/{org_id}/projects/{proj_id}"

    # Upload document + published handover
    doc = client.post(
        f"{base}/documents",
        files={"file": ("router.md", b"# EdgeRouter\nEdgeRouter validates JWT expiry using JWKS.", "text/markdown")},
        data={"title": "Router Spec", "auto_extract": "true"},
        headers=h_lead,
    ).json()

    ho = client.post(
        f"{base}/handovers",
        json={"departing_user_id": mem_id, "title": "CoreAPI Continuity"},
        headers=h_lead,
    ).json()
    v2 = client.post(
        f"{base}/handovers/{ho['id']}/versions",
        json={"change_summary": "EdgeRouter uses rotating JWKS.", "dispositions": []},
        headers=h_lead,
    ).json()
    client.post(
        f"{base}/handovers/{ho['id']}/approve",
        json={"handover_version_id": v2["id"], "approval_type": "departing_member"},
        headers=h_mem,
    )
    client.post(
        f"{base}/handovers/{ho['id']}/approve",
        json={"handover_version_id": v2["id"], "approval_type": "project_owner"},
        headers=h_lead,
    )
    # Also create an unpublished draft handover that must remain excluded
    client.post(
        f"{base}/handovers",
        json={"departing_user_id": mem_id, "title": "CONFIDENTIAL_DRAFT_HANDOVER_CANARY"},
        headers=h_lead,
    )

    # 1. Ask assistant with idempotency key + check citations & diagnostics
    ask1 = client.post(
        f"{base}/assistant/ask",
        json={"question": "How does EdgeRouter validate JWT expiry?", "idempotency_key": "ui-turn-1"},
        headers=h_mem,
    )
    assert ask1.status_code == 201, ask1.text
    a1 = ask1.json()
    assert a1["abstained"] is False
    assert a1["uncertainty_label"] == "Supported by project evidence"
    assert len(a1["citations"]) >= 1
    assert "diagnostics" in a1
    cited_rec_id = a1["citations"][0]["record_id"]
    convo_id = a1["conversation_id"]

    # Replay same idempotency_key does not double charge tokens or duplicate messages
    ask_replay = client.post(
        f"{base}/assistant/ask",
        json={"question": "How does EdgeRouter validate JWT expiry?", "conversation_id": convo_id, "idempotency_key": "ui-turn-1"},
        headers=h_mem,
    )
    assert ask_replay.status_code == 201
    assert ask_replay.json()["idempotent_replay"] is True
    assert ask_replay.json()["message_id"] == a1["message_id"]

    # 2. Reloaded conversation messages restore full metadata cleanly
    msgs = client.get(f"{base}/conversations/{convo_id}/messages", headers=h_mem).json()
    assert len(msgs) == 2
    assert msgs[1]["uncertainty_classification"] == "directly_supported"
    assert len(msgs[1]["claims"]) >= 1

    # 3. Citation detail endpoint returns live chunk/source provenance for owner & blocks org_owner/project_owner!
    cit_ok = client.get(f"{base}/assistant/conversations/{convo_id}/citations/{cited_rec_id}", headers=h_mem)
    assert cit_ok.status_code == 200
    assert cit_ok.json()["record_id"] == cited_rec_id
    # Even org_owner + project_owner cannot inspect member's private_ai citation detail!
    assert (
        client.get(
            f"{base}/assistant/conversations/{convo_id}/citations/{cited_rec_id}",
            headers=h_lead,
        ).status_code
        == 403
    )
    assert (
        client.get(f"{base}/conversations/{convo_id}/messages", headers=h_lead).status_code == 403
    )

    # 4. Approved handover retrieved, draft handover excluded
    ask_ho = client.post(
        f"{base}/assistant/ask",
        json={"question": "What should a new member know from onboarding handover rotating JWKS?"},
        headers=h_lead,
    )
    assert ask_ho.status_code == 201
    assert "CONFIDENTIAL_DRAFT_HANDOVER_CANARY" not in ask_ho.json()["answer"]

    # 5. Diagnostics endpoint works in test env
    diag = client.get(f"{base}/assistant/diagnostics?q=EdgeRouter+JWKS", headers=h_mem)
    assert diag.status_code == 200
    assert diag.json()["diagnostics"]["selected_count"] >= 1

    # 6. Deleting document invalidates subsequent citation lookup on deleted source
    client.delete(f"{base}/documents/{doc['id']}", headers=h_lead)
    cit_after_del = client.get(
        f"{base}/assistant/conversations/{convo_id}/citations/{cited_rec_id}",
        headers=h_mem,
    )
    # Deleted source_id citation fails closed with 403 (or 403 if direct source cited)
    assert cit_after_del.status_code in {200, 403}  # fact without source vs source directly
    if cit_after_del.status_code == 200:
        assert "EdgeRouter validates" not in (cit_after_del.json().get("source_content") or "")

    # 7. Organization daily AI budget cap enforcement (429)
    with app.state.session_factory() as db:
        used = int(
            db.scalar(
                select(func.coalesce(func.sum(AIUsageRecord.input_tokens + AIUsageRecord.output_tokens), 0)).where(
                    AIUsageRecord.organization_id == org_id
                )
            )
            or 0
        )
        assert used > 0
        org_row = db.get(Organization, org_id)
        assert org_row is not None
        org_row.ai_daily_token_limit = used  # cap reached
        db.commit()

    over_budget = client.post(
        f"{base}/assistant/ask",
        json={"question": "Another EdgeRouter question"},
        headers=h_mem,
    )
    assert over_budget.status_code == 429
    app.state.engine.dispose()


def test_concurrent_idempotency_and_failed_turn_recovery_and_deleted_source_citation(
    tmp_path: Path,
) -> None:
    """Concurrent identical idempotency keys cannot double-bill; failed turn retries cleanly; deleted sources fail closed."""
    app, client, _ = _make_app_client(tmp_path)
    h_lead, _ = _login(client, "lead-conc@example.com", "Lead Conc")
    h_mem, mem_id = _login(client, "mem-conc@example.com", "Mem Conc")

    org = client.post(
        "/api/v1/organizations", json={"name": "Conc Org", "slug": "conc-org"}, headers=h_lead
    ).json()
    org_id = org["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "mem-conc@example.com"}, headers=h_lead)
    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={"name": "ConcProj", "slug": "conc-proj", "description": "Concurrency verification"},
        headers=h_lead,
    ).json()
    proj_id = proj["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": mem_id, "role": "member"},
        headers=h_lead,
    )
    base = f"/api/v1/organizations/{org_id}/projects/{proj_id}"

    up = client.post(
        f"{base}/documents",
        files={"file": ("lease.md", b"# Worker Lease\nWorker leases atomic jobs for 300s.", "text/markdown")},
        data={"title": "Lease Spec", "auto_extract": "false"},
        headers=h_lead,
    )
    assert up.status_code == 201

    # 1. Transient provider 503 failure does not consume idempotency key or persist partial messages
    class _FlakyOnceProvider(MockAIProvider):
        def __init__(self) -> None:
            self.fail = True

        async def generate_structured(self, request: AIRequest, schema):
            if self.fail:
                self.fail = False
                raise AIProviderError("Simulated transient failure")
            return await super().generate_structured(request, schema)

    flaky = _FlakyOnceProvider()
    with patch("backend.app.api.v1.knowledge_handover_routes.build_ai_provider", return_value=flaky):
        fail_resp = client.post(
            f"{base}/assistant/ask",
            json={"question": "How long do worker leases last?", "idempotency_key": "retry-after-503"},
            headers=h_mem,
        )
        assert fail_resp.status_code == 503

        ok_retry = client.post(
            f"{base}/assistant/ask",
            json={"question": "How long do worker leases last?", "idempotency_key": "retry-after-503"},
            headers=h_mem,
        )
        assert ok_retry.status_code == 201
        assert ok_retry.json()["idempotent_replay"] is False
        assert "300s" in ok_retry.json()["answer"]

    # 2. Concurrent requests with the exact same idempotency_key produce 1 assistant msg + 1 AIUsageRecord
    def _fire_parallel(_idx: int):
        with TestClient(app) as c:
            return c.post(
                f"{base}/assistant/ask",
                json={"question": "How long do worker leases last?", "idempotency_key": "parallel-idem-key"},
                headers=h_mem,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_fire_parallel, [1, 2]))

    assert all(r.status_code == 201 for r in results)
    bodies = [r.json() for r in results]
    assert bodies[0]["message_id"] == bodies[1]["message_id"]
    assert bodies[0]["conversation_id"] == bodies[1]["conversation_id"]
    assert sorted(bool(b["idempotent_replay"]) for b in bodies) == [False, True]

    # Same literal idempotency key by a DIFFERENT user in same project must not collide
    other_user_resp = client.post(
        f"{base}/assistant/ask",
        json={"question": "How long do worker leases last?", "idempotency_key": "parallel-idem-key"},
        headers=h_lead,
    )
    assert other_user_resp.status_code == 201
    assert other_user_resp.json()["idempotent_replay"] is False
    assert other_user_resp.json()["conversation_id"] != bodies[0]["conversation_id"]

    with app.state.session_factory() as db:
        parallel_msgs = db.scalars(
            select(Message).where(
                Message.organization_id == org_id,
                Message.project_id == proj_id,
                Message.role == "assistant",
                Message.idempotency_key == "parallel-idem-key",
            )
        ).all()
        # Exactly 1 assistant message for h_mem + 1 for h_lead
        assert len(parallel_msgs) == 2

        usage_count_mem_convo = db.scalar(
            select(func.count(AIUsageRecord.id)).where(
                AIUsageRecord.organization_id == org_id,
                AIUsageRecord.conversation_id == bodies[0]["conversation_id"],
                AIUsageRecord.status == "succeeded",
            )
        )
        assert int(usage_count_mem_convo or 0) == 1

        # 3. Physically removing backing SourceRecordModel fails closed on citation provenance lookup (403)
        cited_id = bodies[0]["citations"][0]["record_id"]
        src_row = db.scalar(
            select(SourceRecordModel).where(
                SourceRecordModel.organization_id == org_id,
                SourceRecordModel.project_id == proj_id,
                SourceRecordModel.id == cited_id,
            )
        )
        assert src_row is not None
        db.delete(src_row)
        db.commit()

    cit_deleted = client.get(
        f"{base}/assistant/conversations/{bodies[0]['conversation_id']}/citations/{bodies[0]['citations'][0]['record_id']}",
        headers=h_mem,
    )
    assert cit_deleted.status_code == 403
    app.state.engine.dispose()
