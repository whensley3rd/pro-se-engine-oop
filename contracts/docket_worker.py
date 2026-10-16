"""Contract: background docket work and events for a UI-thread poller.

This is independent of Tk. Starting work returns immediately; the consumer
polls events and renders them on its own thread. Each worker permits one
active operation. The composition root supplies worker-owned services.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

from contracts.auth import Session
from contracts.docket import DocketError, DocketPrintResult, SearchRun
from contracts.progress import Progress


class DocketWorkerEventKind(str, Enum):
    PROGRESS = "progress"
    CAPTCHA = "captcha"
    FINISHED = "finished"


@dataclass(frozen=True)
class DocketWorkerEvent:
    """One event, tagged with a worker-local job id.

    PROGRESS carries ``progress``. CAPTCHA carries ``prompt_id``; only a
    matching acknowledgement resumes that prompt. FINISHED carries either
    ``result`` or ``error`` and is emitted once, after resource cleanup.
    Errors retain their original type/data, including incomplete collection
    summaries. Unexpected exceptions also travel as ``error``.
    """

    job_id: int
    kind: DocketWorkerEventKind
    progress: Progress | None = None
    prompt_id: int | None = None
    result: SearchRun | DocketPrintResult | None = None
    error: BaseException | None = None


class DocketWorkerBusyError(DocketError):
    """An operation is already active; the new operation was not queued."""


class DocketWorkerClosedError(DocketError):
    """The worker has been closed and will not accept more operations."""


class DocketWorker(ABC):
    """Execute docket operations away from the caller's thread.

    No method invokes UI callbacks. A job captures its session, case and
    search ids when submitted; later selection changes cannot retarget it.
    Session/domain validation occurs in the worker through DocketSearcher.
    Errors from execution are FINISHED events, rather than synchronous raises.
    """

    @abstractmethod
    def start_run(self, session: Session, case_id: int, search_id: int) -> int:
        """Start a search run and return its job id without waiting for it.

        Raises DocketWorkerBusyError or DocketWorkerClosedError. A failure
        to launch the thread raises StorageError and leaves the worker idle.
        """

    @abstractmethod
    def start_print(self, session: Session, case_id: int, search_id: int, dest_folder: str) -> int:
        """Start PDF downloads; return its job id. Same raises as start_run."""

    @abstractmethod
    def events(self) -> tuple[DocketWorkerEvent, ...]:
        """Drain queued events without blocking; an idle queue returns ().

        Per-job event order is preserved. Reading an event consumes it.
        Remains usable after close to retrieve the terminal event.
        """

    @abstractmethod
    def answer_captcha(self, job_id: int, prompt_id: int) -> None:
        """Resume the matching human gate; stale/duplicate replies do nothing.

        This acknowledges the human's browser work; it never solves CAPTCHA.
        """

    @abstractmethod
    def cancel(self, job_id: int) -> None:
        """Request cooperative cancellation and release a pending human gate.

        Stale ids do nothing. Saved work is kept. The operation's existing
        stop checks determine when cancellation is observed; no thread or
        browser is forcibly terminated. SearchAbortedError travels in FINISHED
        when cancellation is observed. A completed operation can still succeed
        if its last stop check has already passed.
        """

    @abstractmethod
    def close(self, wait: bool = False) -> None:
        """Idempotently reject new jobs and request active-job cancellation.

        Default is nonblocking for UI shutdown. ``wait=True`` waits for the
        worker's operation and resource cleanup; never use it on the GUI
        thread during an active job. Does not close the user's debug Chrome.
        """
