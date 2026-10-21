"""Contract: progress reporting and cancellation for long-running methods.

A feature method that may take seconds or minutes accepts an optional
``on_progress`` callback and an optional ``stop`` check. Both are supplied by
the caller (the UI or the container); the feature never knows what they do.
The callback may be invoked from whatever thread the feature runs on, so a Tk
caller must marshal to its own loop. A feature that observes ``stop()``
returning ``True`` stops as soon as it safely can and raises the feature's
``*AbortedError``; work already persisted stays persisted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Progress:
    """One progress tick.

    ``phase`` is a stable machine identifier (``"walk"``, ``"hash"``,
    ``"ocr_gate"``...), documented per method, that the UI maps to display
    text. It is never display text itself. ``total`` is ``0`` when unknown.
    ``current`` identifies the item being worked on (a path, a file id, a
    message id) and may be empty.

    ``done`` and ``total`` always count items (files, messages, pages...).
    A method whose work is measured in bytes also fills ``done_bytes`` and
    ``total_bytes``; both are ``0`` when the method does not report bytes, and
    ``total_bytes`` is ``0`` when the total is unknown. Any time-left estimate
    is the caller's computation, never the feature's.
    """

    phase: str
    done: int
    total: int = 0
    current: str = ""
    done_bytes: int = 0
    total_bytes: int = 0


ProgressCallback = Callable[[Progress], None]
StopCheck = Callable[[], bool]
