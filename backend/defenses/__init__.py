"""PromptShield 3-Tier Defense Engine package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.defenses.input_scanner import InputScanner, InputScanResult
    from backend.defenses.output_scanner import OutputScanner, OutputScanResult
    from backend.defenses.pipeline import PromptShieldPipeline, ShieldRunResult
    from backend.defenses.tool_gatekeeper import (
        GatekeeperDecision,
        SessionTaintState,
        ToolGatekeeper,
    )

__all__ = [
    "GatekeeperDecision",
    "InputScanResult",
    "InputScanner",
    "OutputScanResult",
    "OutputScanner",
    "PromptShieldPipeline",
    "SessionTaintState",
    "ShieldRunResult",
    "ToolGatekeeper",
]


def __getattr__(name: str) -> Any:
    if name in {"InputScanner", "InputScanResult"}:
        from backend.defenses import input_scanner

        return getattr(input_scanner, name)
    if name in {"GatekeeperDecision", "SessionTaintState", "ToolGatekeeper"}:
        from backend.defenses import tool_gatekeeper

        return getattr(tool_gatekeeper, name)
    if name in {"OutputScanner", "OutputScanResult"}:
        from backend.defenses import output_scanner

        return getattr(output_scanner, name)
    if name in {"PromptShieldPipeline", "ShieldRunResult"}:
        from backend.defenses import pipeline

        return getattr(pipeline, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
