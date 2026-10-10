"""Contract tests for ``DocketScheduler``.

Driven through the ``portal`` and ``clock`` controllers the builder returns
(see ``conftest.py``). The scheduler's notion of "now" must come from the
clock so the tests can move time forward deterministically.
"""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

import pytest

from contracts import (
    MIN_SCHEDULE_INTERVAL_MINUTES,
    AppError,
    CaseNotFoundError,
    InvalidScheduleError,
    PartyRole,
    Progress,
    ScheduleAbortedError,
    ScheduledRun,
    ScheduledRunStatus,
    ScheduleError,
    ScheduleSettings,
    ScheduleState,
    SearchMode,
    SearchParams,
    SearchRunStatus,
    Session,
    SessionExpiredError,
)

FIVE_MINUTES = ScheduleSettings(enabled=True, min_interval_minutes=5, max_interval_minutes=5)
RANGE = ScheduleSettings(enabled=True, min_interval_minutes=10, max_interval_minutes=20)


@pytest.fixture
def logged_in(schedule_services):
    auth, cases, searcher, scheduler, portal, clock = schedule_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    return auth, searcher, scheduler, portal, clock, session, case


@pytest.fixture
def with_searches(logged_in):
    auth, searcher, scheduler, portal, clock, session, case = logged_in
    portal.publish("20CVD006144-590", style="HENSLEY V. CIONE", status="Pending", filed_date=date(2020, 5, 1),
                   events=(("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020 09:00 AM"),))
    portal.publish("21CVD000001-590", style="OTHER V. CASE", status="Pending")
    first = searcher.save_search(session, case.id, "by attorney", SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"),
                                 "WHITE WESLEY STEVEN", PartyRole.OPPOSING_COUNSEL)
    second = searcher.save_search(session, case.id, "my case", SearchParams(mode=SearchMode.CASE_NUMBER, case_number="20CVD006144-590"))
    return searcher, scheduler, portal, clock, session, case, (first, second)


def _minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (ScheduleError, InvalidScheduleError, ScheduleAbortedError):
        assert issubclass(exc, AppError)


def test_defaults_match_the_legacy_timer():
    s = ScheduleSettings()
    assert (s.enabled, s.min_interval_minutes, s.max_interval_minutes) == (False, 120, 360)
    assert MIN_SCHEDULE_INTERVAL_MINUTES == 5
    assert [m.value for m in ScheduledRunStatus] == ["complete", "partial", "aborted"]


def test_dataclasses_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        FIVE_MINUTES.enabled = False  # type: ignore[misc]
    assert {"run_ids", "changes_found", "searches_failed", "status"} <= {f.name for f in dataclasses.fields(ScheduledRun)}


# --------------------------------------------------------------------------- #
# configure / state
# --------------------------------------------------------------------------- #


def test_unconfigured_case_is_disabled(logged_in):
    _, _, scheduler, _, _, session, case = logged_in
    state = scheduler.state(session, case.id)
    assert isinstance(state, ScheduleState)
    assert (state.case_id, state.settings, state.next_run_at, state.last_run) == (case.id, ScheduleSettings(), None, None)
    assert scheduler.history(session, case.id) == []


def test_enabling_arms_within_the_interval(logged_in):
    _, _, scheduler, _, clock, session, case = logged_in
    state = scheduler.configure(session, case.id, RANGE)
    assert state.settings == RANGE
    assert state.next_run_at is not None and state.next_run_at.tzinfo is not None
    assert 10 <= _minutes(state.next_run_at - clock.now()) <= 20
    assert scheduler.state(session, case.id) == state

    exact = scheduler.configure(session, case.id, FIVE_MINUTES)
    assert exact.next_run_at == clock.now() + timedelta(minutes=5)


def test_disabling_clears_the_due_time(logged_in):
    _, _, scheduler, _, _, session, case = logged_in
    scheduler.configure(session, case.id, RANGE)
    state = scheduler.configure(session, case.id, dataclasses.replace(RANGE, enabled=False))
    assert state.next_run_at is None and state.settings.enabled is False
    assert scheduler.state(session, case.id).next_run_at is None


@pytest.mark.parametrize(
    "bad",
    [
        {"min_interval_minutes": MIN_SCHEDULE_INTERVAL_MINUTES - 1},
        {"min_interval_minutes": 0},
        {"min_interval_minutes": -5},
        {"max_interval_minutes": 9},
        {"min_interval_minutes": 30, "max_interval_minutes": 20},
    ],
)
def test_invalid_intervals_rejected_and_not_stored(logged_in, bad):
    _, _, scheduler, _, _, session, case = logged_in
    before = scheduler.configure(session, case.id, RANGE)
    with pytest.raises(InvalidScheduleError):
        scheduler.configure(session, case.id, dataclasses.replace(RANGE, **bad))
    assert scheduler.state(session, case.id) == before


def test_schedules_are_per_case(schedule_services):
    auth, cases, _, scheduler, _, _ = schedule_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    one = cases.create_case(session, "20-CVD-6144-590")
    other = cases.create_case(session, "21-CVD-1-590")
    scheduler.configure(session, one.id, FIVE_MINUTES)
    assert scheduler.state(session, one.id).settings.enabled
    assert scheduler.state(session, other.id) == ScheduleState(other.id, ScheduleSettings(), None, None)


# --------------------------------------------------------------------------- #
# run_due
# --------------------------------------------------------------------------- #


def test_not_due_runs_nothing(with_searches):
    searcher, scheduler, _, clock, session, case, (first, _) = with_searches
    scheduler.configure(session, case.id, FIVE_MINUTES)
    clock.advance(4)
    assert scheduler.run_due(session, case.id) is None
    assert searcher.runs(session, case.id, first.id) == []
    assert scheduler.history(session, case.id) == []


def test_disabled_never_runs(with_searches):
    searcher, scheduler, _, clock, session, case, (first, _) = with_searches
    clock.advance(10_000)
    assert scheduler.run_due(session, case.id) is None
    assert searcher.runs(session, case.id, first.id) == []


def test_due_batch_runs_every_search_and_rearms(with_searches):
    searcher, scheduler, _, clock, session, case, (first, second) = with_searches
    armed = scheduler.configure(session, case.id, FIVE_MINUTES)
    clock.advance(5)
    run = scheduler.run_due(session, case.id)
    assert isinstance(run, ScheduledRun)
    assert (run.case_id, run.status, run.searches_run, run.searches_failed, run.changes_found) == (case.id, ScheduledRunStatus.COMPLETE, 2, 0, 0)
    assert run.started_at.tzinfo is not None and run.finished_at.tzinfo is not None and run.finished_at >= run.started_at
    assert len(run.run_ids) == 2
    produced = {r.id for s in (first, second) for r in searcher.runs(session, case.id, s.id)}
    assert set(run.run_ids) == produced, "one SearchRun per saved search, in order"
    assert searcher.runs(session, case.id, first.id)[0].id == run.run_ids[0]

    state = scheduler.state(session, case.id)
    assert state.last_run == run
    assert state.next_run_at == clock.now() + timedelta(minutes=5), "re-armed from the time of the batch"
    assert state.next_run_at > armed.next_run_at
    assert scheduler.history(session, case.id) == [run]
    assert scheduler.run_due(session, case.id) is None, "not due again yet"


def test_due_case_without_searches_rearms_silently(logged_in):
    _, _, scheduler, _, clock, session, case = logged_in
    armed = scheduler.configure(session, case.id, FIVE_MINUTES)
    clock.advance(6)
    assert scheduler.run_due(session, case.id) is None
    state = scheduler.state(session, case.id)
    assert state.next_run_at > armed.next_run_at and state.last_run is None
    assert scheduler.history(session, case.id) == []


def test_second_batch_collects_changes(with_searches):
    searcher, scheduler, portal, clock, session, case, _ = with_searches
    scheduler.configure(session, case.id, FIVE_MINUTES)
    clock.advance(5)
    baseline = scheduler.run_due(session, case.id)
    assert baseline is not None and baseline.changes_found == 0
    portal.update("20CVD006144-590", status="Disposed")
    clock.advance(5)
    run = scheduler.run_due(session, case.id)
    assert run is not None and run.changes_found >= 1
    newest = [searcher.runs(session, case.id, s.id)[0] for s in searcher.searches(session, case.id)]
    assert {r.id for r in newest} == set(run.run_ids)
    assert run.changes_found == sum(r.changes_found for r in newest)
    assert [r.id for r in scheduler.history(session, case.id)] == [run.id, baseline.id], "newest first"


# --------------------------------------------------------------------------- #
# run_now
# --------------------------------------------------------------------------- #


def test_run_now_ignores_the_schedule(with_searches):
    searcher, scheduler, _, clock, session, case, (first, second) = with_searches
    run = scheduler.run_now(session, case.id)
    assert (run.status, run.searches_run, len(run.run_ids)) == (ScheduledRunStatus.COMPLETE, 2, 2)
    assert scheduler.state(session, case.id).next_run_at is None, "still disabled"
    assert scheduler.state(session, case.id).last_run == run
    assert scheduler.history(session, case.id) == [run]


def test_run_now_rearms_an_enabled_schedule(with_searches):
    _, scheduler, _, clock, session, case, _ = with_searches
    scheduler.configure(session, case.id, FIVE_MINUTES)
    clock.advance(2)
    scheduler.run_now(session, case.id)
    assert scheduler.state(session, case.id).next_run_at == clock.now() + timedelta(minutes=5)


def test_run_now_with_no_searches_records_an_empty_batch(logged_in):
    _, _, scheduler, _, _, session, case = logged_in
    run = scheduler.run_now(session, case.id)
    assert (run.status, run.searches_run, run.searches_failed, run.changes_found, run.run_ids) == (ScheduledRunStatus.COMPLETE, 0, 0, 0, ())
    assert scheduler.history(session, case.id) == [run]


def test_failed_search_does_not_stop_the_batch(with_searches):
    searcher, scheduler, portal, _, session, case, (attorney, by_number) = with_searches
    portal.failing.add("21CVD000001-590")  # only the attorney search lists this case
    run = scheduler.run_now(session, case.id)
    assert run.status is ScheduledRunStatus.PARTIAL
    assert (run.searches_run, run.searches_failed, run.changes_found) == (2, 1, 0)
    (ok_run,) = searcher.runs(session, case.id, by_number.id)
    assert run.run_ids == (ok_run.id,) and ok_run.status is SearchRunStatus.COMPLETE
    failed = searcher.runs(session, case.id, attorney.id)
    assert all(r.status is SearchRunStatus.FAILED for r in failed)
    assert scheduler.state(session, case.id).last_run == run


def test_stop_aborts_and_records_the_batch(with_searches):
    _, scheduler, _, _, session, case, _ = with_searches
    with pytest.raises(ScheduleAbortedError):
        scheduler.run_now(session, case.id, stop=lambda: True)
    (run,) = scheduler.history(session, case.id)
    assert run.status is ScheduledRunStatus.ABORTED and run.finished_at is not None


def test_progress_is_reported(with_searches):
    _, scheduler, _, _, session, case, _ = with_searches
    ticks: list[Progress] = []
    scheduler.run_now(session, case.id, on_progress=ticks.append)
    assert ticks and {t.phase for t in ticks} <= {"scheduled_search", "search", "case"}
    own = [t for t in ticks if t.phase == "scheduled_search"]
    assert own and all(t.total == 2 for t in own)
    assert {t.current for t in own} >= {"by attorney", "my case"}


# --------------------------------------------------------------------------- #
# guards
# --------------------------------------------------------------------------- #


def test_unknown_case_rejected(logged_in):
    _, _, scheduler, _, _, session, _ = logged_in
    with pytest.raises(CaseNotFoundError):
        scheduler.state(session, 999)
    with pytest.raises(CaseNotFoundError):
        scheduler.configure(session, 999, FIVE_MINUTES)
    with pytest.raises(CaseNotFoundError):
        scheduler.run_due(session, 999)
    with pytest.raises(CaseNotFoundError):
        scheduler.history(session, 999)


def test_unknown_session_rejected(with_searches):
    _, scheduler, _, _, session, case, _ = with_searches
    forged = Session(token="not-a-real-token", user=session.user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        scheduler.state(forged, case.id)
    with pytest.raises(SessionExpiredError):
        scheduler.run_now(forged, case.id)
    assert scheduler.history(session, case.id) == []
