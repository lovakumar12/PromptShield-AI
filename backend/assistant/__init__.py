"""Target enterprise assistant and mock tools package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.assistant.agent import AssistantRunResult, TargetAssistant
    from backend.assistant.tools import BEDROCK_TOOL_CONFIG, EnterpriseToolkit

__all__ = [
    "AssistantRunResult",
    "BEDROCK_TOOL_CONFIG",
    "EnterpriseToolkit",
    "TargetAssistant",
]


def __getattr__(name: str) -> Any:
    if name in {"AssistantRunResult", "TargetAssistant"}:
        from backend.assistant import agent

        return getattr(agent, name)
    if name in {"BEDROCK_TOOL_CONFIG", "EnterpriseToolkit"}:
        from backend.assistant import tools

        return getattr(tools, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
