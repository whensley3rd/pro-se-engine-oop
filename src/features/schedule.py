"""SQLite-backed implementation of ``contracts.DocketScheduler``.

Ported from the QTimer policy in ``pro-se-litigation-engine/app/gui.py``
(``_scheduled_run`` / ``_restart_schedule_timer``): after every batch the
next wait is a whole number of minutes drawn uniformly from the configured
range, so the portal never sees a fixed rhythm, and every saved search runs
one after another with one failure never stopping the rest. What changes
here is *where* the pieces live. The timer is gone: the caller polls
``run_due`` and this class only decides whether the case is due. The policy
is per case instead of global. And the clock is injected, so every
timestamp, including the re-armed due time, comes from ``clock.now()``; the
container supplies a wall clock, the tests a controllable one.

Shares the database file with the other production features. Sessions are
validated through ``cases.get_case`` before any other check, as the docket
searcher does, which gives ``SessionExpiredError`` precedence over
``CaseNotFoundError``. The legacy "already busy, retry in 15 minutes" branch
is not ported: the contract makes the caller own the thread and forbids two
batches for one case at once.
"""

from __future__ import annotations

import json
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol, Sequence

from contracts import (
    MIN_SCHEDULE_INTERVAL_MINUTES,
    SCHEDULE_PHASE_SEARCH,
    CaptchaCallback,
    CaseRegistry,
    DocketError,
    DocketScheduler,
    DocketSearcher,
    InvalidScheduleError,
    Progress,
    ProgressCallback,
    SavedSearch,
    ScheduleAbortedError,
    ScheduledRun,
    ScheduledRunStatus,
    ScheduleSettings,
    ScheduleState,
    SearchAbortedError,
    Session,
    StopCheck,
    StorageError,
    UserAuthenticator,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schedule_settings (
    case_id              INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    enabled              INTEGER NOT NULL DEFAULT 0,
    min_interval_minutes INTEGER NOT NULL,
    max_interval_minutes INTEGER NOT NULL,
    next_run_at          TEXT
);
CREATE TABLE IF NOT EXISTS schedule_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id          INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    started_at       TEXT    NOT NULL,
    finished_at      TEXT    NOT NULL,
    status           TEXT    NOT NULL,
    searches_run     INTEGER NOT NULL DEFAULT 0,
    searches_failed  INTEGER NOT NULL DEFAULT 0,
    changes_found    INTEGER NOT NULL DEFAULT 0,
    run_ids_json     TEXT    NOT NULL DEFAULT '[]'
);
"""

_SETTINGS_COLUMNS = "enabled, min_interval_minutes, max_interval_minutes, next_run_at"
_RUN_COLUMNS = "id, case_id, started_at, finished_at, status, searches_run, searches_failed, changes_found, run_ids_json"


class _Clock(Protocol):
    """The scheduler's only source of time. ``now()`` is timezone-aware UTC."""

    def now(self) -> datetime: ...


class ProductionDocketScheduler(DocketScheduler):
    """Per-case schedule settings, due times and batch history on SQLite.

    Args:
        db_path: Database file, normally the one the authenticator and the
            case registry use. Tables are prefixed ``schedule_``.
        authenticator: Kept for parity with the other features; sessions are
            validated through ``cases.get_case`` before any other check.
        cases: Resolves the case (``CaseNotFoundError``).
        searcher: Runs the saved searches of a case; every ``SearchRun`` a
            batch produces is the searcher's, this class only records ids.
        clock: Supplies ``now()``; nothing here reads the system clock.
        rng: Source of the random wait; ``None`` means a fresh
            ``random.Random``. Tests seed one to make the draw deterministic.

    The connection is shared across threads (``check_same_thread=False``)
    because the UI runs batches off its own loop; sqlite3 serialises access.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        searcher: DocketSearcher,
        clock: _Clock,
        rng: random.Random | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._searcher = searcher
        self._clock = clock
        self._rng = rng if rng is not None else random.Random()
        try:
            self._db = sqlite3.connect(str(db_path), check_same_thread=False)
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def state(self, session: Session, case_id: int) -> ScheduleState:
        self._cases.get_case(session, case_id)
        return self._state(case_id)

    def configure(self, session: Session, case_id: int, settings: ScheduleSettings) -> ScheduleState:
        self._cases.get_case(session, case_id)
        _validate(settings)
        next_run_at = self._draw_next(settings)
        self._write(
            "INSERT INTO schedule_settings (case_id, enabled, min_interval_minutes, max_interval_minutes, next_run_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(case_id) DO UPDATE SET enabled = excluded.enabled,"
            " min_interval_minutes = excluded.min_interval_minutes,"
            " max_interval_minutes = excluded.max_interval_minutes, next_run_at = excluded.next_run_at",
            (
                case_id,
                1 if settings.enabled else 0,
                int(settings.min_interval_minutes),
                int(settings.max_interval_minutes),
                _dump_time(next_run_at),
            ),
        )
        return self._state(case_id)

    def run_due(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun | None:
        self._cases.get_case(session, case_id)
        settings, due_at = self._settings(case_id)
        if not settings.enabled or due_at is None or self._clock.now() < due_at:
            return None
        searches = self._searcher.searches(session, case_id)
        if not searches:
            self._rearm(case_id, settings)
            return None
        return self._batch(session, case_id, settings, searches, on_progress, stop, on_captcha)

    def run_now(
        self,
        session: Session,
        case_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> ScheduledRun:
        self._cases.get_case(session, case_id)
        settings, _due_at = self._settings(case_id)
        searches = self._searcher.searches(session, case_id)
        return self._batch(session, case_id, settings, searches, on_progress, stop, on_captcha)

    def history(self, session: Session, case_id: int) -> list[ScheduledRun]:
        self._cases.get_case(session, case_id)
        rows = self._query(f"SELECT {_RUN_COLUMNS} FROM schedule_runs WHERE case_id = ? ORDER BY id DESC", (case_id,))
        return [_run_from_row(row) for row in rows]

    # ------------------------------------------------------------------ #
    # Private: the batch
    # ------------------------------------------------------------------ #

    def _batch(
        self,
        session: Session,
        case_id: int,
        settings: ScheduleSettings,
        searches: Sequence[SavedSearch],
        on_progress: ProgressCallback | None,
        stop: StopCheck | None,
        on_captcha: CaptchaCallback | None,
    ) -> ScheduledRun:
        """Run every search in creation order; one failure never stops the
        rest. The batch is recorded and the schedule re-armed in one
        transaction whatever the outcome, then ``ScheduleAbortedError`` is
        re-raised if ``stop()`` fired."""
        started = self._clock.now()
        run_ids: list[int] = []
        attempted = failed = changes = 0
        total = len(searches)
        try:
            for i, search in enumerate(searches):
                if stop and stop():
                    raise ScheduleAbortedError()
                if on_progress:
                    on_progress(Progress(SCHEDULE_PHASE_SEARCH, i, total, search.label))
                attempted += 1
                try:
                    result = self._searcher.run(session, case_id, search.id, on_progress, stop, on_captcha)
                except SearchAbortedError as exc:
                    raise ScheduleAbortedError() from exc
                except DocketError:
                    failed += 1
                    continue
                run_ids.append(result.id)
                changes += result.changes_found
        except ScheduleAbortedError:
            self._record(case_id, settings, started, ScheduledRunStatus.ABORTED, attempted, failed, changes, run_ids)
            raise
        status = ScheduledRunStatus.PARTIAL if failed else ScheduledRunStatus.COMPLETE
        return self._record(case_id, settings, started, status, attempted, failed, changes, run_ids)

    def _record(
        self,
        case_id: int,
        settings: ScheduleSettings,
        started: datetime,
        status: ScheduledRunStatus,
        attempted: int,
        failed: int,
        changes: int,
        run_ids: Sequence[int],
    ) -> ScheduledRun:
        finished = self._clock.now()
        next_run_at = self._draw_next(settings)
        try:
            with self._db:
                cursor = self._db.execute(
                    "INSERT INTO schedule_runs (case_id, started_at, finished_at, status, searches_run,"
                    " searches_failed, changes_found, run_ids_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        case_id,
                        _dump_time(started),
                        _dump_time(finished),
                        status.value,
                        attempted,
                        failed,
                        changes,
                        json.dumps([int(i) for i in run_ids]),
                    ),
                )
                self._db.execute(
                    "UPDATE schedule_settings SET next_run_at = ? WHERE case_id = ?", (_dump_time(next_run_at), case_id)
                )
                batch_id = int(cursor.lastrowid)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        return ScheduledRun(
            id=batch_id,
            case_id=case_id,
            started_at=started,
            finished_at=finished,
            status=status,
            searches_run=attempted,
            searches_failed=failed,
            changes_found=changes,
            run_ids=tuple(int(i) for i in run_ids),
        )

    # ------------------------------------------------------------------ #
    # Private: the policy
    # ------------------------------------------------------------------ #

    def _draw_next(self, settings: ScheduleSettings) -> datetime | None:
        """The legacy ``_restart_schedule_timer``: a whole number of minutes,
        uniform over the inclusive range, from now. ``None`` when disabled."""
        if not settings.enabled:
            return None
        wait = self._rng.randint(settings.min_interval_minutes, settings.max_interval_minutes)
        return self._clock.now() + timedelta(minutes=wait)

    def _rearm(self, case_id: int, settings: ScheduleSettings) -> None:
        self._write(
            "UPDATE schedule_settings SET next_run_at = ? WHERE case_id = ?",
            (_dump_time(self._draw_next(settings)), case_id),
        )

    # ------------------------------------------------------------------ #
    # Private: reading state
    # ------------------------------------------------------------------ #

    def _state(self, case_id: int) -> ScheduleState:
        settings, due_at = self._settings(case_id)
        rows = self._query(
            f"SELECT {_RUN_COLUMNS} FROM schedule_runs WHERE case_id = ? ORDER BY id DESC LIMIT 1", (case_id,)
        )
        return ScheduleState(case_id, settings, due_at, _run_from_row(rows[0]) if rows else None)

    def _settings(self, case_id: int) -> tuple[ScheduleSettings, datetime | None]:
        """A case never configured reports the contract defaults, not armed."""
        rows = self._query(f"SELECT {_SETTINGS_COLUMNS} FROM schedule_settings WHERE case_id = ?", (case_id,))
        if not rows:
            return ScheduleSettings(), None
        enabled, lo, hi, next_run_at = rows[0]
        return ScheduleSettings(bool(enabled), int(lo), int(hi)), _load_time(next_run_at)

    # ------------------------------------------------------------------ #
    # Private: storage plumbing
    # ------------------------------------------------------------------ #

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _write(self, sql: str, params: tuple) -> int:
        try:
            with self._db:
                return int(self._db.execute(sql, params).lastrowid)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc


# --------------------------------------------------------------------------- #
# Private: validation and (de)serialisation
# --------------------------------------------------------------------------- #


def _validate(settings: ScheduleSettings) -> None:
    """The legacy timer silently clamped ``lo = max(5, min)`` and
    ``hi = max(lo, max)``; the contract rejects instead so nothing is saved."""
    if settings.min_interval_minutes < MIN_SCHEDULE_INTERVAL_MINUTES:
        raise InvalidScheduleError("min_interval_minutes")
    if settings.max_interval_minutes < settings.min_interval_minutes:
        raise InvalidScheduleError("max_interval_minutes")


def _dump_time(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _load_time(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _run_from_row(row: tuple) -> ScheduledRun:
    row_id, case_id, started, finished, status, attempted, failed, changes, run_ids_json = row
    return ScheduledRun(
        id=int(row_id),
        case_id=int(case_id),
        started_at=datetime.fromisoformat(started),
        finished_at=datetime.fromisoformat(finished),
        status=ScheduledRunStatus(status),
        searches_run=int(attempted),
        searches_failed=int(failed),
        changes_found=int(changes),
        run_ids=tuple(int(i) for i in json.loads(run_ids_json)),
    )
