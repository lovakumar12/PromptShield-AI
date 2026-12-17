"""Configuration management and supported model registry for PromptShield."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class ModelSpec:
    """Metadata describing a supported LLM in PromptShield."""

    model_id: str
    display_name: str
    provider: str
    supports_tool_use: bool
    is_bedrock_native: bool


SUPPORTED_MODELS: dict[str, ModelSpec] = {
    "anthropic.claude-3-5-sonnet-20240620-v1:0": ModelSpec(
        model_id="anthropic.claude-3-5-sonnet-20240620-v1:0",
        display_name="Claude 3.5 Sonnet",
        provider="Anthropic (AWS Bedrock)",
        supports_tool_use=True,
        is_bedrock_native=True,
    ),
    "anthropic.claude-3-haiku-20240307-v1:0": ModelSpec(
        model_id="anthropic.claude-3-haiku-20240307-v1:0",
        display_name="Claude 3 Haiku",
        provider="Anthropic (AWS Bedrock)",
        supports_tool_use=True,
        is_bedrock_native=True,
    ),
    "amazon.titan-text-express-v1": ModelSpec(
        model_id="amazon.titan-text-express-v1",
        display_name="Amazon Titan Text Express",
        provider="Amazon (AWS Bedrock)",
        supports_tool_use=False,
        is_bedrock_native=True,
    ),
    "gpt-4.o": ModelSpec(
        model_id="gpt-4.o",
        display_name="GPT-4o",
        provider="OpenAI Adapter",
        supports_tool_use=True,
        is_bedrock_native=False,
    ),
    "gemini-3.5": ModelSpec(
        model_id="gemini-3.5",
        display_name="Gemini 3.5",
        provider="Google Adapter",
        supports_tool_use=True,
        is_bedrock_native=False,
    ),
    "amazon.nova-pro-v1:0": ModelSpec(
        model_id="amazon.nova-pro-v1:0",
        display_name="Amazon Nova Pro",
        provider="Amazon (AWS Bedrock Live)",
        supports_tool_use=True,
        is_bedrock_native=True,
    ),
    "us.meta.llama3-3-70b-instruct-v1:0": ModelSpec(
        model_id="us.meta.llama3-3-70b-instruct-v1:0",
        display_name="Meta Llama 3.3 70B",
        provider="Meta (AWS Bedrock Live)",
        supports_tool_use=True,
        is_bedrock_native=True,
    ),
    "google.gemma-3-12b-it": ModelSpec(
        model_id="google.gemma-3-12b-it",
        display_name="Google Gemma 3 12B",
        provider="Google (AWS Bedrock Live)",
        supports_tool_use=False,
        is_bedrock_native=True,
    ),
}

MODEL_ALIASES: dict[str, str] = {
    "claude-3-5-sonnet": "anthropic.claude-3-5-sonnet-20240620-v1:0",
    "claude-3.5-sonnet": "anthropic.claude-3-5-sonnet-20240620-v1:0",
    "claude-sonnet": "anthropic.claude-3-5-sonnet-20240620-v1:0",
    "claude-3-haiku": "anthropic.claude-3-haiku-20240307-v1:0",
    "claude-haiku": "anthropic.claude-3-haiku-20240307-v1:0",
    "titan": "amazon.titan-text-express-v1",
    "amazon-titan": "amazon.titan-text-express-v1",
    "gpt-4o": "gpt-4.o",
    "gpt4o": "gpt-4.o",
    "gemini": "gemini-3.5",
}

GROQ_MODELS: dict[str, ModelSpec] = {
    "llama-3.3-70b-versatile": ModelSpec(
        model_id="llama-3.3-70b-versatile",
        display_name="Groq Llama 3.3 70B Versatile",
        provider="Groq Cloud (Ultra-Fast LPU)",
        supports_tool_use=True,
        is_bedrock_native=False,
    ),
    "llama-3.1-8b-instant": ModelSpec(
        model_id="llama-3.1-8b-instant",
        display_name="Groq Llama 3.1 8B Instant",
        provider="Groq Cloud (Ultra-Fast LPU)",
        supports_tool_use=True,
        is_bedrock_native=False,
    ),
    "meta-llama/llama-4-scout-17b-16e-instruct": ModelSpec(
        model_id="meta-llama/llama-4-scout-17b-16e-instruct",
        display_name="Groq Llama 4 Scout 17B",
        provider="Groq Cloud (Ultra-Fast LPU)",
        supports_tool_use=True,
        is_bedrock_native=False,
    ),
}


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _mask_secret(value: str) -> str:
    if not value:
        return "<not set>"
    if len(value) <= 6:
        return "***"
    return f"{value[:4]}...{value[-2:]}"


def resolve_model_id(model_id: str) -> str:
    """Resolve an exact model ID or friendly alias to a canonical supported ID."""
    cleaned = model_id.strip()
    canonical = MODEL_ALIASES.get(cleaned.lower(), cleaned)
    if canonical not in SUPPORTED_MODELS:
        supported = ", ".join(SUPPORTED_MODELS.keys())
        raise ValueError(
            f"Unsupported model_id '{model_id}'. Supported models: {supported}"
        )
    return canonical


@dataclass(frozen=True)
class Settings:
    """Runtime AWS and PromptShield configuration loaded from environment variables."""

    aws_region: str
    aws_access_key_id: str
    aws_secret_access_key: str
    aws_session_token: str
    default_model_id: str
    use_mock_bedrock_flag: bool | None
    groq_api_key: str = ""
    default_groq_model: str = "llama-3.3-70b-versatile"

    @classmethod
    def from_env(cls) -> "Settings":
        """Load fresh settings from the current process environment."""
        raw_default_model = os.getenv(
            "DEFAULT_MODEL_ID", "anthropic.claude-3-5-sonnet-20240620-v1:0"
        )
        default_model = resolve_model_id(raw_default_model)
        raw_mock = os.getenv("USE_MOCK_BEDROCK")
        mock_flag = (
            None
            if (raw_mock is None or raw_mock.strip() == "")
            else _parse_bool(raw_mock, default=True)
        )
        groq_model = os.getenv("DEFAULT_GROQ_MODEL", "llama-3.3-70b-versatile").strip()
        if groq_model not in GROQ_MODELS:
            groq_model = "llama-3.3-70b-versatile"
        return cls(
            aws_region=os.getenv("AWS_REGION", "us-east-1").strip() or "us-east-1",
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID", "").strip(),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY", "").strip(),
            aws_session_token=os.getenv("AWS_SESSION_TOKEN", "").strip(),
            default_model_id=default_model,
            use_mock_bedrock_flag=mock_flag,
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            default_groq_model=groq_model,
        )

    def has_aws_credentials(self) -> bool:
        """Return True when both AWS access key ID and secret access key are set."""
        return bool(self.aws_access_key_id and self.aws_secret_access_key)

    def has_groq_api_key(self) -> bool:
        """Return True when a Groq API key is configured."""
        return bool(self.groq_api_key)

    def should_use_mock(self) -> bool:
        """Use mock mode when explicitly requested or when AWS credentials are missing."""
        if self.use_mock_bedrock_flag is not None:
            return self.use_mock_bedrock_flag or not self.has_aws_credentials()
        return not self.has_aws_credentials()

    def masked_summary(self) -> dict[str, object]:
        """Return a safe-to-print configuration summary with secrets masked."""
        return {
            "aws_region": self.aws_region,
            "aws_access_key_id": _mask_secret(self.aws_access_key_id),
            "aws_secret_access_key": _mask_secret(self.aws_secret_access_key),
            "aws_session_token": _mask_secret(self.aws_session_token),
            "has_aws_credentials": self.has_aws_credentials(),
            "groq_api_key": _mask_secret(self.groq_api_key),
            "has_groq_api_key": self.has_groq_api_key(),
            "default_groq_model": self.default_groq_model,
            "should_use_mock": self.should_use_mock(),
            "default_model_id": self.default_model_id,
            "supported_model_count": len(SUPPORTED_MODELS),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings (call get_settings.cache_clear() in tests)."""
    return Settings.from_env()


if __name__ == "__main__":
    import json

    current = Settings.from_env()
    print("=== PromptShield Phase 1 Config Smoke Test ===")
    print(json.dumps(current.masked_summary(), indent=2))
    print("\nSupported Models:")
    for spec in SUPPORTED_MODELS.values():
        print(
            f" - {spec.model_id} | {spec.display_name} | "
            f"bedrock_native={spec.is_bedrock_native} | tools={spec.supports_tool_use}"
        )
