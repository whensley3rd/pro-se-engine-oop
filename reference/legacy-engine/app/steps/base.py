"""The step contract: every feature exposes `run(ctx) -> StepResult`.

Inputs go to the subclass constructor. Everything the step needs from whoever
runs it (progress reporting, logging, cancellation) arrives in the StepContext,
so a new runner capability is added to the context without changing every step.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List

COMPLETE, CANCELLED = "COMPLETE", "CANCELLED"


def _no_progress(label: str, done: int, total: int) -> None:
    pass


def _no_log(message: str) -> None:
    pass


def _never_stop() -> bool:
    return False


@dataclass
class StepContext:
    progress: Callable[[str, int, int], None] = _no_progress   # label, done, total (total 0 = unknown)
    log: Callable[[str], None] = _no_log
    should_stop: Callable[[], bool] = _never_stop


@dataclass
class StepResult:
    status: str = COMPLETE                                   # COMPLETE | CANCELLED
    data: Dict[str, Any] = field(default_factory=dict)
    messages: List[str] = field(default_factory=list)


class Step(ABC):
    name: str = "step"

    @abstractmethod
    def run(self, ctx: StepContext) -> StepResult:
        """Do the work. Raise on failure; return CANCELLED if ctx.should_stop() ended it early."""
