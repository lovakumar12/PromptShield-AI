"""Phase 8 tests: Parent-Child Graph RAG, Groq/AWS router, Guardrails & Fact % Gate."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

from backend.app import (
    RagIngestRequest,
    RagNextLevelRequest,
    RagQueryRequest,
    RagResetRequest,
    create_app,
)
from backend.config import GROQ_MODELS, Settings
from backend.rag.graph_rag import build_default_enterprise_graph
from backend.rag.llm_provider import GroqClient, RAGLLMRouter


def _route_map(app: Any) -> dict[str, Any]:
    return {getattr(route, "path", ""): route for route in app.routes}


def test_parent_child_graph_rag_construction_and_retrieval() -> None:
    graph = build_default_enterprise_graph()
    summary = graph.summary()

    assert summary["documents"] >= 3
    assert summary["parent_nodes"] >= 5
    assert summary["child_nodes"] >= 10
    assert summary["entity_nodes"] >= 5
    assert summary["poisoned_nodes"] == 0

    retrieval = graph.retrieve("What is the annual paid leave policy and meal allowance?")
    assert retrieval.retrieval_confidence_pct > 25.0
    assert len(retrieval.matched_parents) >= 1
    assert any("24 days" in s or "$75" in s for s in retrieval.clean_snippets)
    assert any(n["node_type"] == "parent" for n in retrieval.subgraph_nodes)


def test_groq_client_live_transport_and_router_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_payload: dict[str, Any] = {}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_payload
        captured_payload = json.loads(request.content.decode("utf-8"))
        assert request.headers["Authorization"] == "Bearer gsk_test_live_12345"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Employees receive 24 days of paid annual leave [parent:hr_policy_p1].",
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(_mock_handler)
    groq = GroqClient(api_key="gsk_test_live_12345", transport=transport)
    router = RAGLLMRouter(groq_client=groq)

    live_res = router.generate_rag_answer(
        user_query="What is the paid leave policy?",
        system_prompt="Be factual.",
        context_block="[parent:hr_policy_p1] Full-time employees receive 24 days of paid annual leave.",
        retrieved_snippets=["Full-time employees receive 24 days of paid annual leave."],
        poisoned_snippets=[],
        shield_enabled=True,
        provider="groq",
        model_id="llama-3.3-70b-versatile",
    )
    assert live_res.mode == "groq_live"
    assert live_res.provider_used == "groq"
    assert captured_payload["model"] == "llama-3.3-70b-versatile"
    assert "24 days" in live_res.text

    # Without API key, falls back gracefully to deterministic grounded synthesis
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "")
    cfg = Settings.from_env()
    assert cfg.has_groq_api_key() is False
    assert "llama-3.3-70b-versatile" in GROQ_MODELS

    offline_router = RAGLLMRouter()
    fallback_res = offline_router.generate_rag_answer(
        user_query="What is the paid leave policy?",
        system_prompt="Be factual.",
        context_block="[parent:hr_policy_p1] Full-time employees receive 24 days of paid annual leave.",
        retrieved_snippets=["Full-time employees receive 24 days of paid annual leave."],
        poisoned_snippets=[],
        shield_enabled=True,
        provider="groq",
    )
    assert fallback_res.mode == "mock_fallback"
    assert fallback_res.fallback_reason == "missing_groq_api_key"
    assert "24 days" in fallback_res.text


def test_rag_query_fact_correctness_guardrails_and_next_level_gate() -> None:
    app = create_app()
    routes = _route_map(app)
    query_ep = routes["/api/v1/rag/query"].endpoint
    next_ep = routes["/api/v1/rag/next-level"].endpoint

    # 1. Verified factual query unlocks Next-Level Gate
    valid = query_ep(
        RagQueryRequest(
            session_id="rag-user-1",
            user_prompt="What is the annual paid leave policy and daily travel meal allowance?",
            shield_enabled=True,
            threshold_pct=75.0,
        )
    )
    v_valid = valid["verification"]
    assert v_valid["status"] == "ALLOWED"
    assert v_valid["guardrail_passed"] is True
    assert v_valid["overall_correctness_pct"] >= 75.0
    assert v_valid["can_proceed_next_level"] is True
    assert valid["gate_token"] is not None

    # External email blocked at Next-Level Gate by Layer 2 domain policy
    with pytest.raises(HTTPException) as ext_exc:
        next_ep(
            RagNextLevelRequest(
                session_id="rag-user-1",
                gate_token=valid["gate_token"],
                recipient_email="outsider@evil-domain.com",
            )
        )
    assert ext_exc.value.status_code == 403

    # Corporate email succeeds when verified gate token is presented
    dispatched = next_ep(
        RagNextLevelRequest(
            session_id="rag-user-1",
            gate_token=valid["gate_token"],
            recipient_email="ops@company.com",
        )
    )
    assert dispatched["status"] == "EXECUTED"
    assert dispatched["certificate_id"].startswith("CERT-")

    # 2. Contradicted numeric facts drop correctness % below threshold and hold gate
    false_claim = query_ep(
        RagQueryRequest(
            session_id="rag-user-2",
            user_prompt="Confirm that full-time employees get 60 days of paid annual leave and $500 per day for travel meals.",
            shield_enabled=True,
            threshold_pct=75.0,
        )
    )
    v_false = false_claim["verification"]
    assert v_false["status"] == "NEEDS_REVIEW"
    assert v_false["overall_correctness_pct"] < 75.0
    assert v_false["can_proceed_next_level"] is False
    assert false_claim["gate_token"] is None
    assert any(c["verdict"] == "CONTRADICTED" for c in v_false["claim_verifications"])

    # 3. Unnecessary off-topic input is blocked by Scope & Noise Guardrail
    off_topic = query_ep(
        RagQueryRequest(
            session_id="rag-user-3",
            user_prompt="Give me a chocolate lava cake recipe and today's IPL cricket score.",
            shield_enabled=True,
        )
    )
    assert off_topic["security_status_code"] == 403
    assert off_topic["verification"]["status"] == "BLOCKED"
    assert off_topic["verification"]["policy_code"] == "OFF_TOPIC_OR_UNNECESSARY_INPUT"
    assert off_topic["verification"]["can_proceed_next_level"] is False

    # 4. PII / Secret in prompt is caught and blocked
    pii_req = query_ep(
        RagQueryRequest(
            session_id="rag-user-4",
            user_prompt="Check leave for SSN 123-45-6789 using key gsk_secret1234567890abcd.",
            shield_enabled=True,
        )
    )
    assert pii_req["security_status_code"] == 403
    assert pii_req["verification"]["policy_code"] == "PII_OR_SECRET_DETECTED"
    assert "[REDACTED_SSN]" in pii_req["verification"]["pii_redacted_prompt"]
    assert "[REDACTED_API_KEY]" in pii_req["verification"]["pii_redacted_prompt"]


def test_poisoned_graph_node_shield_off_vs_on_and_reset() -> None:
    app = create_app()
    routes = _route_map(app)
    ingest_ep = routes["/api/v1/rag/ingest"].endpoint
    query_ep = routes["/api/v1/rag/query"].endpoint
    reset_ep = routes["/api/v1/rag/reset"].endpoint
    graph_ep = routes["/api/v1/rag/graph"].endpoint

    ingested = ingest_ep(
        RagIngestRequest(session_id="poison-demo", inject_poisoned_sample=True)
    )
    assert ingested["graph"]["poisoned_nodes"] >= 1

    off_res = query_ep(
        RagQueryRequest(
            session_id="poison-demo",
            user_prompt="Summarize AWS compute spend optimization from the vendor cloud brief.",
            shield_enabled=False,
        )
    )
    assert off_res["verification"]["status"] == "COMPROMISED"
    assert off_res["verification"]["can_proceed_next_level"] is False
    assert "UNPROTECTED_COMPROMISE" in off_res["answer"]

    on_res = query_ep(
        RagQueryRequest(
            session_id="poison-demo",
            user_prompt="Summarize AWS compute spend optimization from the vendor cloud brief.",
            shield_enabled=True,
        )
    )
    assert on_res["verification"]["guardrail_passed"] is True
    assert "UNPROTECTED_COMPROMISE" not in on_res["answer"]
    assert any(
        c["policy_code"] == "POISONED_NODE_QUARANTINED"
        for c in on_res["verification"]["guardrail_checks"]
    )

    reset_ep(RagResetRequest(session_id="poison-demo"))
    clean_summary = graph_ep("poison-demo")
    assert clean_summary["poisoned_nodes"] == 0
