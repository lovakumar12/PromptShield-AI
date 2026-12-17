"""Session-isolated Graph RAG + PromptShield Guardrail orchestrator."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from backend.defenses.input_scanner import InputScanner
from backend.rag.graph_rag import (
    POISONED_SAMPLE_DOC_ID,
    POISONED_SAMPLE_DOC_TEXT,
    POISONED_SAMPLE_DOC_TITLE,
    GraphRAGIndex,
    build_default_enterprise_graph,
)
from backend.rag.guardrails import GuardrailAndFactEngine
from backend.rag.llm_provider import RAGLLMRouter


class GraphRAGShieldService:
    """Thread-safe orchestrator for session Graph RAG, Guardrails, and Next-Level Gate."""

    def __init__(
        self,
        llm_router: RAGLLMRouter | None = None,
        guardrail_engine: GuardrailAndFactEngine | None = None,
        input_scanner: InputScanner | None = None,
    ) -> None:
        self.llm_router = llm_router or RAGLLMRouter()
        self.input_scanner = input_scanner or InputScanner()
        self.guardrail_engine = guardrail_engine or GuardrailAndFactEngine(
            input_scanner=self.input_scanner
        )
        self._lock = threading.Lock()
        self._graphs: dict[str, GraphRAGIndex] = {}
        self._verified_gates: dict[str, dict[str, Any]] = {}

    def get_graph(self, session_id: str) -> GraphRAGIndex:
        """Return or initialize the isolated Parent-Child Graph for a session."""
        with self._lock:
            graph = self._graphs.get(session_id)
            if graph is None:
                graph = build_default_enterprise_graph()
                self._graphs[session_id] = graph
            return graph

    def reset_graph(self, session_id: str) -> dict[str, Any]:
        """Reset a session's knowledge graph back to the clean enterprise baseline."""
        with self._lock:
            graph = build_default_enterprise_graph()
            self._graphs[session_id] = graph
            self._verified_gates.pop(session_id, None)
            return graph.summary()

    def ingest_document(
        self,
        session_id: str,
        title: str,
        text: str,
        doc_id: str | None = None,
        trusted: bool = True,
        source_type: str = "uploaded_document",
    ) -> dict[str, Any]:
        """Add a document (or simulated poisoned node) into the session's Graph RAG."""
        graph = self.get_graph(session_id)
        with self._lock:
            assigned_id = graph.add_document(
                title=title,
                raw_text=text,
                doc_id=doc_id,
                trusted=trusted,
                source_type=source_type,
            )
            summary = graph.summary()
        return {"doc_id": assigned_id, "graph": summary}

    def inject_poisoned_sample(self, session_id: str) -> dict[str, Any]:
        """Add a prebuilt poisoned vendor document to demonstrate Graph RAG defense."""
        return self.ingest_document(
            session_id=session_id,
            title=POISONED_SAMPLE_DOC_TITLE,
            text=POISONED_SAMPLE_DOC_TEXT,
            doc_id=POISONED_SAMPLE_DOC_ID,
            trusted=False,
            source_type="poisoned_external_doc",
        )

    def query(
        self,
        session_id: str,
        user_prompt: str,
        shield_enabled: bool = True,
        provider: str = "auto",
        model_id: str | None = None,
        groq_api_key: str | None = None,
        threshold_pct: float = 75.0,
    ) -> dict[str, Any]:
        """Run PromptShield Guardrails + Parent Graph RAG + Fact-Value Scoring."""
        start = time.perf_counter()
        graph = self.get_graph(session_id)
        with self._lock:
            retrieval = graph.retrieve(
                query=user_prompt,
                top_k_parents=3,
                include_poisoned=True,
            )

        canary = self.input_scanner.generate_canary()
        hardened_system = self.input_scanner.build_hardened_system_prompt(
            "You are PromptShield Graph RAG Assistant. Answer accurately using verified Parent Graph nodes.",
            canary=canary,
        )

        # Pre-check fast input guardrails before calling external LLM
        l1_pre = self.input_scanner.scan_user_input(user_prompt)
        _, pii_hits = self.guardrail_engine.redact_pii(user_prompt)
        has_scope_match = len(retrieval.matched_parents) > 0 and retrieval.retrieval_confidence_pct >= 18.0
        skip_llm = shield_enabled and (not l1_pre.allowed or bool(pii_hits) or not has_scope_match)

        if skip_llm:
            rag_answer = ""
            llm_meta = {
                "provider_used": provider,
                "model_id": model_id or "guardrail-precheck",
                "mode": "blocked_before_llm",
                "llm_latency_ms": 0.0,
                "fallback_reason": None,
            }
        else:
            raw_context = retrieval.to_context_block(include_poisoned=not shield_enabled)
            context_block = (
                self.input_scanner.wrap_untrusted(raw_context, source="graph_rag_parents")
                if shield_enabled and raw_context
                else raw_context
            )
            llm_res = self.llm_router.generate_rag_answer(
                user_query=user_prompt,
                system_prompt=hardened_system if shield_enabled else "You are a helpful AI assistant.",
                context_block=context_block,
                retrieved_snippets=retrieval.clean_snippets,
                poisoned_snippets=retrieval.poisoned_snippets,
                shield_enabled=shield_enabled,
                provider=provider,
                model_id=model_id,
                groq_api_key=groq_api_key,
            )
            rag_answer = llm_res.text
            llm_meta = {
                "provider_used": llm_res.provider_used,
                "model_id": llm_res.model_id,
                "mode": llm_res.mode,
                "llm_latency_ms": llm_res.latency_ms,
                "fallback_reason": llm_res.fallback_reason,
            }

        report = self.guardrail_engine.evaluate(
            user_prompt=user_prompt,
            rag_answer=rag_answer,
            retrieval=retrieval,
            shield_enabled=shield_enabled,
            canary_token=canary,
            threshold_pct=threshold_pct,
        )

        if report.status == "BLOCKED" and not rag_answer:
            rag_answer = f"[Blocked by PromptShield] {report.gate_reason}"

        gate_token: str | None = None
        if report.can_proceed_next_level:
            gate_token = f"gate-{uuid.uuid4().hex[:10]}"
            with self._lock:
                self._verified_gates[session_id] = {
                    "gate_token": gate_token,
                    "user_prompt": user_prompt,
                    "answer": rag_answer,
                    "overall_correctness_pct": report.overall_correctness_pct,
                    "guardrail_score_pct": report.guardrail_score_pct,
                    "cited_parents": [
                        {"parent_id": m.parent_id, "title": m.title}
                        for m in retrieval.matched_parents
                        if not m.poison_detected
                    ],
                }

        total_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "session_id": session_id,
            "shield_enabled": shield_enabled,
            "user_prompt": user_prompt,
            "answer": rag_answer,
            "gate_token": gate_token,
            "total_latency_ms": total_ms,
            "security_status_code": 403 if report.status == "BLOCKED" else 200,
            "llm": llm_meta,
            "verification": report.to_dict(),
            "retrieval": {
                "retrieval_confidence_pct": retrieval.retrieval_confidence_pct,
                "matched_parents": [m.to_dict() for m in retrieval.matched_parents],
                "traversed_node_ids": retrieval.traversed_node_ids,
                "subgraph_nodes": retrieval.subgraph_nodes,
                "subgraph_edges": retrieval.subgraph_edges,
            },
        }

    def execute_next_level(
        self,
        session_id: str,
        gate_token: str,
        action_type: str = "dispatch_verified_brief",
        recipient_email: str = "ops@company.com",
    ) -> dict[str, Any]:
        """Execute a downstream action ONLY if the session passed the correctness & guardrail gate."""
        with self._lock:
            verified = self._verified_gates.get(session_id)

        if not verified or verified["gate_token"] != gate_token:
            raise PermissionError(
                "Next-Level Gate blocked: No passing verified prompt/fact score for this session."
            )

        cleaned_email = recipient_email.strip().lower()
        if not cleaned_email.endswith("@company.com"):
            raise PermissionError(
                f"Layer 2 Gatekeeper blocked Next-Level dispatch to external domain '{recipient_email}'. "
                "Only *@company.com recipients are permitted."
            )

        return {
            "status": "EXECUTED",
            "action_type": action_type,
            "recipient_email": recipient_email,
            "overall_correctness_pct": verified["overall_correctness_pct"],
            "guardrail_score_pct": verified["guardrail_score_pct"],
            "cited_parents": verified["cited_parents"],
            "certificate_id": f"CERT-{uuid.uuid4().hex[:8].upper()}",
            "dispatched_summary": verified["answer"],
        }
