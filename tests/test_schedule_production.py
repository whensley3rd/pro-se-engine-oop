"""Behaviour of ``ProductionDocketScheduler`` beyond the contract tests:
persistence across a restart, the injected clock and rng as the only sources
of time and randomness, and the shape of what is stored."""

from __future__ import annotations

import random
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from contracts import (
    ScheduleAbortedError,
    ScheduledRunStatus,
    ScheduleSettings,
    SearchMode,
    SearchParams,
    StorageError,
)
from src.features import (
    ProductionAuthenticator,
    ProductionCaseRegistry,
    ProductionDocketScheduler,
    ProductionDocketSearcher,
)
from src.testing.mocks import MockClock
from tests.docket_fake import FakePortal

START = datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc)
RANGE = ScheduleSettings(enabled=True, min_interval_minutes=10, max_interval_minutes=20)


@pytest.fixture
def world(tmp_path: Path):
    db = tmp_path / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)
    cases = ProductionCaseRegistry(db, auth)
    portal = FakePortal()
    searcher = ProductionDocketSearcher(db, auth, cases, portal=portal)
    clock = MockClock(START)
    scheduler = ProductionDocketScheduler(db, auth, cases, searcher, clock, rng=random.Random(7))
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    portal.publish("20CVD006144-590", style="HENSLEY V. CIONE", status="Pending", filed_date=date(2020, 5, 1))
    searcher.save_search(session, case.id, "my case", SearchParams(mode=SearchMode.CASE_NUMBER, case_number="20CVD006144-590"))
    return db, auth, cases, searcher, portal, clock, scheduler, session, case


def _reopen(db: Path, auth, cases, searcher, clock) -> ProductionDocketScheduler:
    return ProductionDocketScheduler(db, auth, cases, searcher, clock)


# --------------------------------------------------------------------------- #
# persistence
# --------------------------------------------------------------------------- #


def test_settings_and_due_time_survive_a_restart(world):
    db, auth, cases, searcher, _, clock, scheduler, session, case = world
    armed = scheduler.configure(session, case.id, RANGE)
    again = _reopen(db, auth, cases, searcher, clock)
    assert again.state(session, case.id) == armed


def test_history_survives_a_restart(world):
    db, auth, cases, searcher, _, clock, scheduler, session, case = world
    scheduler.configure(session, case.id, RANGE)
    clock.advance(20)
    run = scheduler.run_due(session, case.id)
    assert run is not None
    again = _reopen(db, auth, cases, searcher, clock)
    assert again.history(session, case.id) == [run]
    assert again.state(session, case.id).last_run == run


def test_incomplete_collection_is_a_failed_search_in_partial_batch(world):
    _, _, _, searcher, portal, _, scheduler, session, case = world
    portal.incomplete = ("Grid", 2, "navigation_timeout")
    batch = scheduler.run_now(session, case.id)
    assert batch.status is ScheduledRunStatus.PARTIAL
    assert batch.searches_run == batch.searches_failed == 1
    assert batch.run_ids == () and batch.changes_found == 0
    assert searcher.runs(session, case.id, 1)[0].status.value == "failed"
    assert len(searcher.cases(session, case.id, 1)) == 1


def test_aborted_batch_is_recorded_before_the_error_escapes(world):
    db, auth, cases, searcher, _, clock, scheduler, session, case = world
    armed = scheduler.configure(session, case.id, ScheduleSettings(True, 5, 5))
    clock.advance(1)
    with pytest.raises(ScheduleAbortedError):
        scheduler.run_now(session, case.id, stop=lambda: True)
    again = _reopen(db, auth, cases, searcher, clock)
    (run,) = again.history(session, case.id)
    assert run.status is ScheduledRunStatus.ABORTED
    assert (run.searches_run, run.run_ids) == (0, ())
    assert run.started_at == run.finished_at == clock.now()
    rearmed = again.state(session, case.id).next_run_at
    assert rearmed == clock.now() + timedelta(minutes=5) and rearmed > armed.next_run_at, "re-armed even after an abort"


def test_deleting_the_case_removes_its_schedule(world):
    db, _, _, _, _, _, scheduler, session, case = world
    scheduler.configure(session, case.id, RANGE)
    scheduler.run_now(session, case.id)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("DELETE FROM cases WHERE id = ?", (case.id,))
        settings = conn.execute("SELECT COUNT(*) FROM schedule_settings").fetchone()[0]
        runs = conn.execute("SELECT COUNT(*) FROM schedule_runs").fetchone()[0]
    assert (settings, runs) == (0, 0)


# --------------------------------------------------------------------------- #
# clock and rng
# --------------------------------------------------------------------------- #


def test_timestamps_come_from_the_clock_not_the_wall(world):
    _, _, _, _, _, clock, scheduler, session, case = world
    run = scheduler.run_now(session, case.id)
    assert run.started_at == START and run.finished_at == START
    clock.advance(90)
    state = scheduler.configure(session, case.id, ScheduleSettings(True, 5, 5))
    assert state.next_run_at == START + timedelta(minutes=95)


def test_wait_is_drawn_from_the_injected_rng(world):
    _, _, _, _, _, clock, scheduler, session, case = world
    expected = random.Random(7).randint(10, 20)
    state = scheduler.configure(session, case.id, RANGE)
    assert state.next_run_at == clock.now() + timedelta(minutes=expected)


def test_every_wait_is_a_whole_number_of_minutes_in_range(world):
    _, _, _, _, _, clock, scheduler, session, case = world
    scheduler.configure(session, case.id, RANGE)
    for _ in range(25):
        clock.advance(20)
        run = scheduler.run_due(session, case.id)
        assert run is not None
        wait = scheduler.state(session, case.id).next_run_at - clock.now()
        assert wait.total_seconds() % 60 == 0
        assert 10 <= wait.total_seconds() / 60 <= 20


def test_run_due_exactly_at_the_due_time(world):
    _, _, _, _, _, clock, scheduler, session, case = world
    state = scheduler.configure(session, case.id, RANGE)
    clock.advance((state.next_run_at - clock.now()).total_seconds() / 60)
    assert clock.now() == state.next_run_at
    assert scheduler.run_due(session, case.id) is not None


# --------------------------------------------------------------------------- #
# storage failures
# --------------------------------------------------------------------------- #


def test_unopenable_database_is_a_storage_error(tmp_path: Path, world):
    _, auth, cases, searcher, _, clock, _, _, _ = world
    with pytest.raises(StorageError):
        ProductionDocketScheduler(tmp_path / "missing-dir" / "x.db", auth, cases, searcher, clock)
