"""A ``DocketScheduler`` that emails what its batches find.

The scheduler contract deliberately never sends anything: it records the id
of every ``SearchRun`` a batch produced and leaves the rest to the container.
This decorator is that rest. It wraps any ``DocketScheduler``, delegates
every method unchanged, and after ``run_due`` / ``run_now`` collects the
changes of each run in ``ScheduledRun.run_ids`` through the
``DocketSearcher`` and hands them to the ``Notifier`` when there are any.

A ``NotifyError`` (nothing configured, no master key, SMTP down, ...) is
written to the application log and never fails the batch: the searches ran
and were recorded, and the UI shows the batch as usual. Nothing about the
notification settings is logged, only the exception's own message.
"""

from __future__ import annotations

import logging

from contracts import (
    CaptchaCallback,
    ChangeRecord,
    DocketScheduler,
    DocketSearcher,
    Notifier,
    NotifyError,
    ProgressCallback,
    ScheduledRun,
    ScheduleSettings,
    ScheduleState,
    Session,
    StopCheck,
)

_log = logging.getLogger(__name__)


class _NotifyingScheduler(DocketScheduler):
    """``inner`` with change notifications bolted on. ``searcher`` must be the
    same ``DocketSearcher`` ``inner`` runs its batches through, so the run ids
    it reports resolve."""

    def __init__(self, inner: DocketScheduler, searcher: DocketSearcher, notifier: Notifier) -> None:
        self._inner = inner
        self._searcher = searcher
        self._notifier = notifier

    # -- delegated unchanged ------------------------------------------------ #

    def state(self, session: Session, case_id: int) -> ScheduleState:
        return self._inner.state(session, case_id)

    def configure(self, session: Session, case_id: int, settings: ScheduleSettings) -> ScheduleState:
        return self._inner.configure(session, case_id, settings)

    def history(self, session: Session, case_id: int) -> list[ScheduledRun]:
        return self._inner.history(session, case_id)

    # -- batches, followed by a notification -------------------------------- #

    def run_due(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun | None:
        run = self._inner.run_due(session, case_id, on_progress, stop, on_captcha)
        if run is not None:
            self._notify(session, run)
        return run

    def run_now(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun:
        run = self._inner.run_now(session, case_id, on_progress, stop, on_captcha)
        self._notify(session, run)
        return run

    def _notify(self, session: Session, run: ScheduledRun) -> None:
        """Send one message covering every change the batch detected. An
        aborted batch raises out of ``inner`` before this is reached, so it
        is never notified; its runs stay visible through the searcher."""
        changes: list[ChangeRecord] = []
        for run_id in run.run_ids:
            changes.extend(self._searcher.changes(session, run.case_id, run_id))
        if not changes:
            return
        try:
            self._notifier.send(session, changes)
        except NotifyError as exc:
            _log.warning(
                "batch %d of case %d found %d change(s) but no notification was sent: %s: %s",
                run.id, run.case_id, len(changes), type(exc).__name__, exc,
            )
