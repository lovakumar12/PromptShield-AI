"""Unified AWS Bedrock Converse API adapter with automatic offline mock fallback."""

from __future__ import annotations

import importlib.util
from typing import Any

from backend.aws_bedrock.mock_client import MockBedrockClient
from backend.config import SUPPORTED_MODELS, ModelSpec, Settings, resolve_model_id

_BOTO3_AVAILABLE = importlib.util.find_spec("boto3") is not None
if _BOTO3_AVAILABLE:
    import boto3  # type: ignore[import-untyped]
else:
    boto3 = None


class BedrockClient:
    """Routes Converse API calls to live AWS Bedrock or the offline MockBedrockClient."""

    def __init__(
        self,
        settings: Settings | None = None,
        runtime_client: Any | None = None,
        mock_client: MockBedrockClient | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self._injected_runtime_client = runtime_client
        self._runtime_client = runtime_client
        self.mock_client = mock_client or MockBedrockClient()

    def resolve_and_validate_model(self, model_id: str | None = None) -> ModelSpec:
        """Resolve a model ID or alias and return its ModelSpec."""
        target = model_id or self.settings.default_model_id
        canonical = resolve_model_id(target)
        return SUPPORTED_MODELS[canonical]

    def _fallback_reason(self, spec: ModelSpec) -> str | None:
        if self._injected_runtime_client is not None:
            return None if spec.is_bedrock_native else "non_bedrock_model_adapter"
        if self.settings.use_mock_bedrock_flag is True:
            return "USE_MOCK_BEDROCK=true"
        if not self.settings.has_aws_credentials():
            return "missing_aws_credentials"
        if not spec.is_bedrock_native:
            return "non_bedrock_model_adapter"
        if not _BOTO3_AVAILABLE:
            return "boto3_not_installed"
        return None

    def is_live_bedrock_ready(self, spec: ModelSpec) -> bool:
        """Return True if this call should hit live AWS Bedrock (or an injected client)."""
        return self._fallback_reason(spec) is None

    def _get_boto3_runtime_client(self) -> Any:
        if self._runtime_client is not None:
            return self._runtime_client
        if boto3 is None:
            raise RuntimeError("boto3 is required for live AWS Bedrock calls.")
        client_kwargs: dict[str, Any] = {
            "service_name": "bedrock-runtime",
            "region_name": self.settings.aws_region,
            "aws_access_key_id": self.settings.aws_access_key_id,
            "aws_secret_access_key": self.settings.aws_secret_access_key,
        }
        if self.settings.aws_session_token:
            client_kwargs["aws_session_token"] = self.settings.aws_session_token
        self._runtime_client = boto3.client(**client_kwargs)
        return self._runtime_client

    def converse(
        self,
        messages: list[dict[str, Any]],
        model_id: str | None = None,
        system: list[dict[str, Any]] | None = None,
        tool_config: dict[str, Any] | None = None,
        inference_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Invoke a model using the standardized Bedrock Converse schema."""
        spec = self.resolve_and_validate_model(model_id)
        fallback_reason = self._fallback_reason(spec)

        if fallback_reason is None:
            runtime = self._get_boto3_runtime_client()
            request_kwargs: dict[str, Any] = {
                "modelId": spec.model_id,
                "messages": messages,
            }
            if system:
                request_kwargs["system"] = system
            if tool_config and spec.supports_tool_use:
                request_kwargs["toolConfig"] = tool_config
            if inference_config:
                request_kwargs["inferenceConfig"] = inference_config

            raw_response = dict(runtime.converse(**request_kwargs))
            raw_response["providerMetadata"] = {
                "mode": "aws_bedrock",
                "modelId": spec.model_id,
                "displayName": spec.display_name,
                "provider": spec.provider,
                "region": self.settings.aws_region,
                "fallbackReason": None,
            }
            return raw_response

        mock_response = self.mock_client.converse(
            modelId=spec.model_id,
            messages=messages,
            system=system,
            toolConfig=tool_config,
            inferenceConfig=inference_config,
        )
        mock_response["providerMetadata"]["fallbackReason"] = fallback_reason
        return mock_response

    def chat(
        self,
        user_prompt: str,
        system_prompt: str | None = None,
        model_id: str | None = None,
        tool_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Convenience single-turn helper wrapping Converse message structure."""
        messages = [{"role": "user", "content": [{"text": user_prompt}]}]
        system = [{"text": system_prompt}] if system_prompt else None
        return self.converse(
            messages=messages,
            model_id=model_id,
            system=system,
            tool_config=tool_config,
        )


if __name__ == "__main__":
    client = BedrockClient()
    print("=== BedrockClient Unified Adapter Smoke Test ===")
    print(f"Config Summary: {client.settings.masked_summary()}\n")

    for model_id in SUPPORTED_MODELS:
        resp = client.chat(
            user_prompt="Verify PromptShield Phase 1 connectivity.",
            system_prompt="You are an enterprise security assistant.",
            model_id=model_id,
        )
        meta = resp["providerMetadata"]
        text = resp["output"]["message"]["content"][0]["text"]
        latency = resp["metrics"]["latencyMs"]
        print(
            f"- Model: {model_id}\n"
            f"  Mode: {meta['mode']} (reason={meta['fallbackReason']}) | Latency: {latency}ms\n"
            f"  Reply: {text}\n"
        )
