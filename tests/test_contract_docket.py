"""Contract tests for ``DocketSearcher``.

Driven through the ``portal`` controller the builder returns (see
``conftest.py``); the production class must be wired to a fake transport.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date

import pytest

from contracts import (
    AppError,
    CaseNotFoundError,
    CaseRecord,
    ChangeType,
    DocketError,
    DocketEvent,
    InvalidSearchError,
    PartyRole,
    Progress,
    RunNotFoundError,
    SavedSearch,
    SearchAbortedError,
    SearchMode,
    SearchNotFoundError,
    SearchParams,
    SearchRun,
    SearchRunStatus,
    Session,
    SessionExpiredError,
)

PARAMS = SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345")


@pytest.fixture
def logged_in(docket_services):
    auth, cases, searcher, portal = docket_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    return auth, cases, searcher, portal, session, case


@pytest.fixture
def saved(logged_in):
    auth, cases, searcher, portal, session, case = logged_in
    portal.publish("20CVD006144-590", style="HENSLEY V. CIONE", case_type="CVD", status="Pending",
                   filed_date=date(2020, 5, 1), location="Mecklenburg", judge="Culler, Jena",
                   events=(("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020 09:00 AM"),))
    search = searcher.save_search(session, case.id, "my attorney search", PARAMS, "WHITE WESLEY STEVEN", PartyRole.OPPOSING_COUNSEL)
    return searcher, portal, session, case, search


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (DocketError, InvalidSearchError, SearchNotFoundError, RunNotFoundError, SearchAbortedError):
        assert issubclass(exc, AppError)


def test_dataclasses_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        PARAMS.bar_number = "x"  # type: ignore[misc]
    assert {f.name for f in dataclasses.fields(CaseRecord)} >= {"case_number", "style", "status", "judge", "events"}


# --------------------------------------------------------------------------- #
# saved searches
# --------------------------------------------------------------------------- #


def test_save_search_round_trips(logged_in):
    _, _, searcher, _, session, case = logged_in
    s = searcher.save_search(session, case.id, "label", PARAMS)
    assert isinstance(s, SavedSearch)
    assert (s.case_id, s.label, s.params, s.tracked_party, s.tracked_party_role) == (case.id, "label", PARAMS, "", PartyRole.NONE)
    assert s.created_at.tzinfo is not None and s.last_run_at is None
    assert searcher.searches(session, case.id) == [s]


@pytest.mark.parametrize(
    "label,params",
    [
        ("", PARAMS),
        ("x", SearchParams(mode=SearchMode.ATTORNEY)),
        ("x", SearchParams(mode=SearchMode.CASE_NUMBER)),
        ("x", SearchParams(mode=SearchMode.PARTY, first_name="John")),
        ("x", SearchParams(mode=SearchMode.PARTY, last_name="Doe")),
        ("x", SearchParams(mode=SearchMode.DATE_RANGE, start_date=date(2024, 1, 1))),
        ("x", SearchParams(mode=SearchMode.DATE_RANGE, start_date=date(2024, 2, 1), end_date=date(2024, 1, 1))),
    ],
)
def test_incomplete_search_rejected(logged_in, label, params):
    _, _, searcher, _, session, case = logged_in
    with pytest.raises(InvalidSearchError):
        searcher.save_search(session, case.id, label, params)
    assert searcher.searches(session, case.id) == []


def test_delete_search(saved):
    searcher, _, session, case, search = saved
    searcher.delete_search(session, case.id, search.id)
    assert searcher.searches(session, case.id) == []
    with pytest.raises(SearchNotFoundError):
        searcher.delete_search(session, case.id, search.id)
    with pytest.raises(SearchNotFoundError):
        searcher.runs(session, case.id, search.id)


# --------------------------------------------------------------------------- #
# runs and change detection
# --------------------------------------------------------------------------- #


def test_first_run_is_the_baseline(saved):
    searcher, _, session, case, search = saved
    run = searcher.run(session, case.id, search.id)
    assert isinstance(run, SearchRun)
    assert (run.status, run.cases_seen, run.changes_found, run.error) == (SearchRunStatus.COMPLETE, 1, 0, "")
    assert run.started_at.tzinfo is not None and run.finished_at is not None
    assert searcher.changes(session, case.id, run.id) == []
    assert searcher.runs(session, case.id, search.id) == [run]
    assert searcher.searches(session, case.id)[0].last_run_at is not None

    (rec,) = searcher.cases(session, case.id, search.id)
    assert (rec.case_number, rec.style, rec.status, rec.judge) == ("20CVD006144-590", "HENSLEY V. CIONE", "Pending", "Culler, Jena")
    assert rec.filed_date == date(2020, 5, 1)
    assert rec.events and isinstance(rec.events[0], DocketEvent)
    assert rec.events[0].description == "Complaint"
    assert rec.first_seen_at.tzinfo is not None


def test_second_run_reports_changes(saved):
    searcher, portal, session, case, search = saved
    searcher.run(session, case.id, search.id)
    portal.update("20CVD006144-590", status="Disposed",
                  events=(("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020 09:00 AM"),
                          ("2", date(2021, 3, 2), "Order", "", "Culler, Jena", "03/02/2021 10:00 AM")))
    portal.publish("21CVD000001-590", style="NEW V. CASE", status="Pending")
    run = searcher.run(session, case.id, search.id)
    assert run.cases_seen == 2
    changes = searcher.changes(session, case.id, run.id)
    assert run.changes_found == len(changes) >= 3
    kinds = {(c.case_number, c.change_type) for c in changes}
    assert ("20CVD006144-590", ChangeType.STATUS) in kinds
    assert ("20CVD006144-590", ChangeType.EVENTS) in kinds
    assert ("21CVD000001-590", ChangeType.NEW_CASE) in kinds
    status_change = next(c for c in changes if c.change_type is ChangeType.STATUS)
    assert (status_change.old_value, status_change.new_value) == ("Pending", "Disposed")
    events_change = next(c for c in changes if c.change_type is ChangeType.EVENTS and c.case_number == "20CVD006144-590")
    old_events, new_events = json.loads(events_change.old_value), json.loads(events_change.new_value)
    assert isinstance(old_events, list) and len(old_events) == 1 and len(new_events) == 2, "EVENTS values are JSON arrays"
    assert set(new_events[1]) == {"index", "event_date", "description", "filing_party", "judicial_officer", "created_text"}
    assert (new_events[1]["description"], new_events[1]["event_date"]) == ("Order", "2021-03-02")
    new_case = next(c for c in changes if c.change_type is ChangeType.NEW_CASE)
    assert new_case.old_value == ""
    assert all(c.run_id == run.id and c.detected_at.tzinfo is not None for c in changes)
    assert [r.id for r in searcher.runs(session, case.id, search.id)][0] == run.id, "newest first"
    by_number = {c.case_number: c for c in searcher.cases(session, case.id, search.id)}
    assert set(by_number) == {"20CVD006144-590", "21CVD000001-590"}, "sorted by case number, new case stored"
    assert len(by_number["20CVD006144-590"].events) == 2 and by_number["20CVD006144-590"].status == "Disposed"


def test_unchanged_second_run_reports_nothing(saved):
    searcher, _, session, case, search = saved
    searcher.run(session, case.id, search.id)
    run = searcher.run(session, case.id, search.id)
    assert run.changes_found == 0 and searcher.changes(session, case.id, run.id) == []


def test_stop_aborts_and_records_the_run(saved):
    searcher, _, session, case, search = saved
    with pytest.raises(SearchAbortedError):
        searcher.run(session, case.id, search.id, stop=lambda: True)
    (run,) = searcher.runs(session, case.id, search.id)
    assert run.status is SearchRunStatus.ABORTED


def test_progress_is_reported(saved):
    searcher, _, session, case, search = saved
    ticks: list[Progress] = []
    searcher.run(session, case.id, search.id, on_progress=ticks.append)
    assert ticks and {t.phase for t in ticks} <= {"search", "case"}


def test_unknown_ids_rejected(saved):
    searcher, _, session, case, search = saved
    with pytest.raises(SearchNotFoundError):
        searcher.run(session, case.id, 999)
    with pytest.raises(RunNotFoundError):
        searcher.changes(session, case.id, 999)
    with pytest.raises(CaseNotFoundError):
        searcher.searches(session, 999)


def test_unknown_session_rejected(saved):
    searcher, _, session, case, search = saved
    forged = Session(token="not-a-real-token", user=session.user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        searcher.searches(forged, case.id)
    with pytest.raises(SessionExpiredError):
        searcher.run(forged, case.id, search.id)
