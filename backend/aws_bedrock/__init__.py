"""AWS Bedrock client and offline simulator package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.aws_bedrock.bedrock_client import BedrockClient
    from backend.aws_bedrock.mock_client import MockBedrockClient

__all__ = ["BedrockClient", "MockBedrockClient"]


def __getattr__(name: str) -> Any:
    if name == "BedrockClient":
        from backend.aws_bedrock.bedrock_client import BedrockClient

        return BedrockClient
    if name == "MockBedrockClient":
        from backend.aws_bedrock.mock_client import MockBedrockClient

        return MockBedrockClient
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
