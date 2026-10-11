"""Contract: scheduled docket checks.

The legacy app re-ran every saved search on a timer: a random interval
between a configured minimum and maximum (so the portal never sees a fixed
rhythm), one search after another, then the timer was re-armed. The timer
itself lived in the GUI. Here the *policy* and the *batch* live behind this
interface and the clock stays with the caller: the UI or container polls
``run_due`` as often as it likes (once a minute is plenty) and the scheduler
decides whether anything is due. Nothing in this contract starts a thread.

Scheduling is per case. Each case has its own ``ScheduleSettings`` and its
own next due time, and a batch runs every saved search of that case through
the ``DocketSearcher`` the implementation was built with, in creation order.
One failed search does not stop the rest. The batch records the id of every
``SearchRun`` it produced so the container can fetch the changes and hand
them to the ``Notifier``; the scheduler itself never sends anything.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from contracts.auth import Session
from contracts.docket import CaptchaCallback
from contracts.errors import AppError
from contracts.progress import ProgressCallback, StopCheck

#: The shortest interval a schedule may be configured with, in minutes. The
#: portal is shared public infrastructure; polling faster than this is abuse.
MIN_SCHEDULE_INTERVAL_MINUTES = 5

#: Progress ``phase`` emitted once per saved search in a batch, with ``total``
#: set to the number of searches and ``current`` to the search label. Ticks
#: from the underlying ``DocketSearcher.run`` are forwarded unchanged.
SCHEDULE_PHASE_SEARCH = "scheduled_search"


class ScheduledRunStatus(str, Enum):
    COMPLETE = "complete"  # every search ran
    PARTIAL = "partial"  # at least one search raised; the rest ran
    ABORTED = "aborted"  # ``stop()`` returned ``True`` part-way


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ScheduleSettings:
    """When the case's searches re-run on their own. Each wait is a whole
    number of minutes drawn uniformly from ``min_interval_minutes`` to
    ``max_interval_minutes`` inclusive."""

    enabled: bool = False
    min_interval_minutes: int = 120
    max_interval_minutes: int = 360


@dataclass(frozen=True)
class ScheduledRun:
    """One batch over a case's saved searches.

    ``searches_run`` counts every search attempted, failures included.
    ``run_ids`` are the ids of the ``SearchRun`` rows that completed, in the
    order the searches ran; a search that raised has no entry (its
    ``FAILED`` row, when the searcher recorded one, is visible through
    ``DocketSearcher.runs``). ``changes_found`` is the sum over ``run_ids``.
    ``finished_at`` is set even for an ``ABORTED`` batch.
    """

    id: int
    case_id: int
    started_at: datetime
    finished_at: datetime
    status: ScheduledRunStatus
    searches_run: int
    searches_failed: int
    changes_found: int
    run_ids: tuple[int, ...]


@dataclass(frozen=True)
class ScheduleState:
    """``next_run_at`` is ``None`` while the schedule is disabled. ``last_run``
    is the most recent batch, scheduled or manual, or ``None``."""

    case_id: int
    settings: ScheduleSettings
    next_run_at: datetime | None
    last_run: ScheduledRun | None


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class ScheduleError(AppError):
    """Base class for scheduling failures."""


class InvalidScheduleError(ScheduleError):
    """``min_interval_minutes`` is below ``MIN_SCHEDULE_INTERVAL_MINUTES`` or
    ``max_interval_minutes`` is below the minimum. Nothing is saved."""


class ScheduleAbortedError(ScheduleError):
    """``stop()`` returned ``True``. The batch is recorded as ``ABORTED`` with
    the searches that did run; the schedule is still re-armed."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class DocketScheduler(ABC):
    """Decides when a case's saved searches are due and runs them as a batch."""

    @abstractmethod
    def state(self, session: Session, case_id: int) -> ScheduleState:
        """Current settings, next due time and last batch for the case. A
        case that was never configured reports ``ScheduleSettings()``.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def configure(self, session: Session, case_id: int, settings: ScheduleSettings) -> ScheduleState:
        """Replace the case's schedule settings and re-arm. When ``enabled``,
        ``next_run_at`` is drawn afresh from the new interval starting now;
        when disabled it is ``None``.

        Raises:
            InvalidScheduleError: Interval out of range; nothing saved.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The settings could not be persisted.
        """

    @abstractmethod
    def run_due(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun | None:
        """Run the batch if the schedule is enabled and ``next_run_at`` has
        passed; otherwise return ``None`` and touch nothing. A due case with
        no saved searches is re-armed without recording a batch and also
        returns ``None``. After a batch (even an aborted one) the schedule is
        re-armed from the current time. The caller must not run two batches
        for one case at once; it owns the thread.

        Raises:
            ScheduleAbortedError: ``stop()`` returned ``True``.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The batch could not be recorded.
        """

    @abstractmethod
    def run_now(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun:
        """Run every saved search of the case immediately, whether or not the
        schedule is enabled or due, and record the batch. An enabled schedule
        is re-armed afterwards. A case with no saved searches records a
        ``COMPLETE`` batch with ``searches_run == 0``.

        Raises:
            ScheduleAbortedError: ``stop()`` returned ``True``.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The batch could not be recorded.
        """

    @abstractmethod
    def history(self, session: Session, case_id: int) -> list[ScheduledRun]:
        """Every batch recorded for the case, newest first.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """
