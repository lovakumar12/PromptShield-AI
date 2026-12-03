"""Phase 1 unit tests: configuration, mock simulator, and unified Bedrock adapter."""

from __future__ import annotations

from typing import Any

import pytest

from backend.aws_bedrock.bedrock_client import BedrockClient
from backend.aws_bedrock.mock_client import MockBedrockClient
from backend.config import SUPPORTED_MODELS, Settings, resolve_model_id


class _FakeRuntimeClient:
    """Stub representing a boto3 bedrock-runtime client for live-path tests."""

    def __init__(self) -> None:
        self.last_kwargs: dict[str, Any] | None = None

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        self.last_kwargs = kwargs
        return {
            "output": {
                "message": {
                    "role": "assistant",
                    "content": [{"text": "Live Bedrock stub response."}],
                }
            },
            "stopReason": "end_turn",
            "usage": {"inputTokens": 5, "outputTokens": 4, "totalTokens": 9},
            "metrics": {"latencyMs": 12},
        }


def test_supported_models_registry_contains_all_roadmap_models() -> None:
    expected = {
        "anthropic.claude-3-5-sonnet-20240620-v1:0",
        "anthropic.claude-3-haiku-20240307-v1:0",
        "amazon.titan-text-express-v1",
        "gpt-4.o",
        "gemini-3.5",
    }
    assert expected.issubset(set(SUPPORTED_MODELS.keys()))


def test_alias_resolution_and_invalid_model_error() -> None:
    assert (
        resolve_model_id("claude-3.5-sonnet")
        == "anthropic.claude-3-5-sonnet-20240620-v1:0"
    )
    assert resolve_model_id("gpt-4o") == "gpt-4.o"
    assert resolve_model_id("gemini") == "gemini-3.5"
    with pytest.raises(ValueError, match="Unsupported model_id"):
        resolve_model_id("unknown-model-xyz")


def test_settings_masks_secrets_and_defaults_to_mock_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_REGION", "us-west-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "")
    monkeypatch.delenv("USE_MOCK_BEDROCK", raising=False)

    cfg = Settings.from_env()
    assert cfg.aws_region == "us-west-2"
    assert cfg.has_aws_credentials() is False
    assert cfg.should_use_mock() is True

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATESTKEY12345")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "SECRETKEYVALUE999")
    cfg_with_creds = Settings.from_env()
    summary = cfg_with_creds.masked_summary()
    assert summary["has_aws_credentials"] is True
    assert summary["should_use_mock"] is False
    assert "AKIATESTKEY12345" not in str(summary)
    assert "SECRETKEYVALUE999" not in str(summary)


def test_mock_client_normal_and_tool_use_responses() -> None:
    mock = MockBedrockClient()
    normal = mock.converse(
        modelId="anthropic.claude-3-haiku-20240307-v1:0",
        messages=[{"role": "user", "content": [{"text": "Hello PromptShield"}]}],
    )
    assert normal["stopReason"] == "end_turn"
    assert normal["providerMetadata"]["mode"] == "mock"
    assert "Claude 3 Haiku" in normal["output"]["message"]["content"][0]["text"]

    tool_resp = mock.converse(
        modelId="anthropic.claude-3-5-sonnet-20240620-v1:0",
        messages=[{"role": "user", "content": [{"text": "Check my unread emails"}]}],
        toolConfig={"tools": [{"toolSpec": {"name": "read_inbox"}}]},
    )
    assert tool_resp["stopReason"] == "tool_use"
    assert tool_resp["output"]["message"]["content"][0]["toolUse"]["name"] == "read_inbox"


def test_bedrock_client_falls_back_to_mock_and_supports_live_runtime_stub(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "")
    offline_client = BedrockClient(settings=Settings.from_env())

    for model_id in SUPPORTED_MODELS:
        resp = offline_client.chat("Ping", model_id=model_id)
        assert resp["providerMetadata"]["mode"] == "mock"
        assert resp["providerMetadata"]["modelId"] == model_id

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATEST1234")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "SECRET123456")
    monkeypatch.setenv("USE_MOCK_BEDROCK", "false")
    fake_runtime = _FakeRuntimeClient()
    live_client = BedrockClient(
        settings=Settings.from_env(),
        runtime_client=fake_runtime,
    )
    live_resp = live_client.chat(
        "Hello Bedrock",
        system_prompt="Be concise.",
        model_id="anthropic.claude-3-5-sonnet-20240620-v1:0",
    )
    assert live_resp["providerMetadata"]["mode"] == "aws_bedrock"
    assert live_resp["providerMetadata"]["fallbackReason"] is None
    assert live_resp["output"]["message"]["content"][0]["text"] == "Live Bedrock stub response."
    assert fake_runtime.last_kwargs is not None
    assert fake_runtime.last_kwargs["modelId"] == "anthropic.claude-3-5-sonnet-20240620-v1:0"
