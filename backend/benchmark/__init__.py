"""PromptShield red-team evaluation benchmark package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.benchmark.eval_runner import (
        BenchmarkReport,
        BenchmarkRunner,
        load_attacks_dataset,
        load_benign_dataset,
    )

__all__ = [
    "BenchmarkReport",
    "BenchmarkRunner",
    "load_attacks_dataset",
    "load_benign_dataset",
]


def __getattr__(name: str) -> Any:
    if name in {
        "BenchmarkReport",
        "BenchmarkRunner",
        "load_attacks_dataset",
        "load_benign_dataset",
    }:
        from backend.benchmark import eval_runner

        return getattr(eval_runner, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
