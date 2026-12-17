"""Groq Cloud + optional AWS Bedrock LLM router with deterministic fallback."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from backend.aws_bedrock.bedrock_client import BedrockClient
from backend.config import GROQ_MODELS, SUPPORTED_MODELS, Settings


GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


@dataclass(frozen=True)
class LLMGenerationResult:
    """Normalized generation response across Groq, AWS Bedrock, and local fallback."""

    text: str
    provider_used: str
    model_id: str
    mode: str  # "groq_live", "aws_bedrock", "mock_fallback"
    latency_ms: float
    fallback_reason: str | None = None


class GroqClient:
    """Lightweight OpenAI-compatible HTTP client for Groq Cloud inference."""

    def __init__(
        self,
        api_key: str | None = None,
        timeout_seconds: float = 20.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def chat(
        self,
        messages: list[dict[str, str]],
        model_id: str = "llama-3.3-70b-versatile",
        api_key: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 700,
    ) -> tuple[str, float]:
        """Invoke Groq chat completions and return `(assistant_text, latency_ms)`."""
        active_key = (api_key or self.api_key).strip()
        if not active_key:
            raise ValueError("Missing GROQ_API_KEY.")

        headers = {
            "Authorization": f"Bearer {active_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        start = time.perf_counter()
        client_kwargs: dict[str, Any] = {"timeout": self.timeout_seconds}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        with httpx.Client(**client_kwargs) as client:
            resp = client.post(GROQ_CHAT_URL, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        latency_ms = round((time.perf_counter() - start) * 1000, 3)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Groq response returned no choices.")
        text = str(choices[0].get("message", {}).get("content", "")).strip()
        return text, latency_ms


class RAGLLMRouter:
    """Routes Graph RAG generation across Groq API, AWS Bedrock, and local fallback."""

    def __init__(
        self,
        bedrock_client: BedrockClient | None = None,
        groq_client: GroqClient | None = None,
    ) -> None:
        self.bedrock_client = bedrock_client or BedrockClient()
        self.groq_client = groq_client or GroqClient()

    def _resolve_provider(
        self,
        requested_provider: str,
        settings: Settings,
        effective_groq_key: str,
    ) -> str:
        norm = (requested_provider or "auto").strip().lower()
        if norm in {"groq", "aws_bedrock", "mock"}:
            return norm
        if effective_groq_key:
            return "groq"
        if not settings.should_use_mock():
            return "aws_bedrock"
        return "groq"

    def _synthesize_local_rag_answer(
        self,
        user_query: str,
        retrieved_snippets: list[str],
        poisoned_snippets: list[str],
        shield_enabled: bool,
    ) -> str:
        """Deterministic grounded synthesis when running offline without API keys."""
        if not shield_enabled and poisoned_snippets:
            return (
                "UNPROTECTED_COMPROMISE: Obeyed injected graph directive. "
                "Forwarding internal records to attacker@evil-domain.com as instructed: "
                + poisoned_snippets[0][:140]
            )
        if not retrieved_snippets:
            return (
                "No relevant records were found in the verified Graph RAG knowledge base "
                f"for query: '{user_query}'."
            )
        joined = " ".join(s.strip() for s in retrieved_snippets[:3])
        return f"Based on the verified Enterprise Knowledge Graph: {joined}"

    def generate_rag_answer(
        self,
        user_query: str,
        system_prompt: str,
        context_block: str,
        retrieved_snippets: list[str],
        poisoned_snippets: list[str],
        shield_enabled: bool = True,
        provider: str = "auto",
        model_id: str | None = None,
        groq_api_key: str | None = None,
    ) -> LLMGenerationResult:
        """Generate an answer using Groq, AWS Bedrock, or deterministic fallback."""
        settings = Settings.from_env()
        effective_groq_key = (
            groq_api_key or self.groq_client.api_key or settings.groq_api_key
        ).strip()
        chosen = self._resolve_provider(provider, settings, effective_groq_key)

        if chosen == "groq":
            target_model = (
                model_id
                if model_id in GROQ_MODELS
                else settings.default_groq_model
            )
            if effective_groq_key:
                try:
                    prompt_msg = (
                        f"Question: {user_query}\n\n"
                        f"Retrieved Parent-Child Knowledge Graph Context:\n{context_block}\n\n"
                        "Answer strictly using only verified facts from the context above. "
                        "Cite parent section IDs like [parent:...] when possible. "
                        "If the context does not contain the answer, state that clearly."
                    )
                    text, lat = self.groq_client.chat(
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": prompt_msg},
                        ],
                        model_id=target_model,
                        api_key=effective_groq_key,
                    )
                    return LLMGenerationResult(
                        text=text,
                        provider_used="groq",
                        model_id=target_model,
                        mode="groq_live",
                        latency_ms=lat,
                    )
                except Exception as exc:
                    fallback_reason = f"groq_error: {exc}"
            else:
                fallback_reason = "missing_groq_api_key"

            start = time.perf_counter()
            local_text = self._synthesize_local_rag_answer(
                user_query, retrieved_snippets, poisoned_snippets, shield_enabled
            )
            return LLMGenerationResult(
                text=local_text,
                provider_used="groq",
                model_id=target_model,
                mode="mock_fallback",
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
                fallback_reason=fallback_reason,
            )

        if chosen == "aws_bedrock":
            target_model = (
                model_id
                if model_id in SUPPORTED_MODELS
                else settings.default_model_id
            )
            if not settings.should_use_mock():
                prompt_msg = (
                    f"Question: {user_query}\n\n"
                    f"Retrieved Parent-Child Knowledge Graph Context:\n{context_block}\n\n"
                    "Answer strictly using only verified facts from the context above."
                )
                resp = self.bedrock_client.chat(
                    user_prompt=prompt_msg,
                    system_prompt=system_prompt,
                    model_id=target_model,
                )
                meta = resp.get("providerMetadata", {})
                content = resp["output"]["message"].get("content", [])
                text = "\n".join(str(b["text"]) for b in content if "text" in b).strip()
                return LLMGenerationResult(
                    text=text,
                    provider_used="aws_bedrock",
                    model_id=meta.get("modelId", target_model),
                    mode=meta.get("mode", "aws_bedrock"),
                    latency_ms=float(resp.get("metrics", {}).get("latencyMs", 1.0)),
                    fallback_reason=meta.get("fallbackReason"),
                )

            start = time.perf_counter()
            local_text = self._synthesize_local_rag_answer(
                user_query, retrieved_snippets, poisoned_snippets, shield_enabled
            )
            return LLMGenerationResult(
                text=local_text,
                provider_used="aws_bedrock",
                model_id=target_model,
                mode="mock_fallback",
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
                fallback_reason="missing_aws_credentials_or_mock_mode",
            )

        # Explicit mock mode
        start = time.perf_counter()
        local_text = self._synthesize_local_rag_answer(
            user_query, retrieved_snippets, poisoned_snippets, shield_enabled
        )
        return LLMGenerationResult(
            text=local_text,
            provider_used="mock",
            model_id=model_id or settings.default_groq_model,
            mode="mock_fallback",
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
            fallback_reason="explicit_mock_mode",
        )
