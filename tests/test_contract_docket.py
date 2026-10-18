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
    IncompleteCollectionError,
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


def test_incomplete_run_processes_subset_and_never_establishes_baseline(saved):
    searcher, portal, session, case, search = saved
    portal.incomplete = ("Grid", 2, "navigation_timeout")
    with pytest.raises(IncompleteCollectionError) as caught:
        searcher.run(session, case.id, search.id)
    failed = caught.value.run
    assert failed == searcher.runs(session, case.id, search.id)[0]
    assert failed.status is SearchRunStatus.FAILED
    assert failed.cases_seen == 1 and failed.changes_found == 0 and failed.error
    assert failed.finished_at.tzinfo is not None
    assert len(searcher.cases(session, case.id, search.id)) == 1
    assert searcher.searches(session, case.id)[0].last_run_at is None
    portal.incomplete = None
    portal.publish("21CVD000001-590", style="Another case")
    complete = searcher.run(session, case.id, search.id)
    assert complete.status is SearchRunStatus.COMPLETE
    assert complete.cases_seen == 2 and complete.changes_found == 0


def test_incomplete_run_preserves_prior_success_timestamp_and_changes(saved):
    searcher, portal, session, case, search = saved
    searcher.run(session, case.id, search.id)
    timestamp = searcher.searches(session, case.id)[0].last_run_at
    portal.update("20CVD006144-590", style="Changed style")
    portal.incomplete = ("CaseResultsGrid_a", 2, "navigation_timeout")
    with pytest.raises(IncompleteCollectionError) as caught:
        searcher.run(session, case.id, search.id)
    run = caught.value.run
    assert run.cases_seen == 1 and run.changes_found == 1
    assert len(searcher.changes(session, case.id, run.id)) == 1
    assert searcher.searches(session, case.id)[0].last_run_at == timestamp


def test_incomplete_download_saves_subset_and_keeps_existing_pdfs(saved, tmp_path):
    searcher, portal, session, case, search = saved
    first = searcher.print_dockets(session, case.id, search.id, str(tmp_path))
    assert first.saved == 1
    original = {p: p.read_bytes() for p in tmp_path.rglob("*.pdf")}
    portal.publish("21CVD000001-590", style="Another case")
    portal.incomplete = ("Grid", 2, "missing_next")
    with pytest.raises(IncompleteCollectionError) as caught:
        searcher.print_dockets(session, case.id, search.id, str(tmp_path))
    result = caught.value.print_result
    assert caught.value.run is None
    assert result.saved == 1 and result.failed == 0
    assert result.finished_at.tzinfo is not None
    assert len(list(tmp_path.rglob("*.pdf"))) == 2
    assert all(p.read_bytes() == data for p, data in original.items())


def test_stop_takes_priority_over_incomplete_subset(saved):
    searcher, portal, session, case, search = saved
    portal.incomplete = ("Grid", 2, "navigation_timeout")
    with pytest.raises(SearchAbortedError):
        searcher.run(session, case.id, search.id, stop=lambda: True)
    assert searcher.runs(session, case.id, search.id)[0].status is SearchRunStatus.ABORTED
    assert searcher.cases(session, case.id, search.id) == []


@pytest.mark.parametrize("download", [False, True])
def test_stop_after_partial_collection_does_not_start_processing(saved, tmp_path, monkeypatch, download):
    searcher, portal, session, case, search = saved
    portal.incomplete = ("Grid", 2, "navigation_timeout")
    stopped = False
    original_search = portal.search

    def stop_after_search(*args, **kwargs):
        nonlocal stopped
        result = original_search(*args, **kwargs)
        stopped = True
        return result

    monkeypatch.setattr(portal, "search", stop_after_search)
    with pytest.raises(SearchAbortedError):
        if download:
            searcher.print_dockets(session, case.id, search.id, str(tmp_path), stop=lambda: stopped)
        else:
            searcher.run(session, case.id, search.id, stop=lambda: stopped)
    assert searcher.cases(session, case.id, search.id) == []
    assert list(tmp_path.rglob("*.pdf")) == []
    if not download:
        assert searcher.runs(session, case.id, search.id)[0].status is SearchRunStatus.ABORTED


def test_incomplete_subset_attempts_other_cases_after_one_detail_failure(saved, tmp_path):
    searcher, portal, session, case, search = saved
    portal.publish("21CVD000001-590", style="Another case")
    portal.failing.add("20CVD006144-590")
    portal.incomplete = ("Grid", 2, "navigation_timeout")
    with pytest.raises(IncompleteCollectionError) as caught:
        searcher.run(session, case.id, search.id)
    assert caught.value.run.cases_seen == 1
    assert "20CVD006144-590" in caught.value.run.error
    assert [c.case_number for c in searcher.cases(session, case.id, search.id)] == ["21CVD000001-590"]
    with pytest.raises(IncompleteCollectionError) as caught:
        searcher.print_dockets(session, case.id, search.id, str(tmp_path))
    assert caught.value.print_result.saved == 1
    assert caught.value.print_result.failed == 1
    assert caught.value.print_result.cases_found == 2
    [failure] = caught.value.print_result.failures
    assert failure.case_number == "20CVD006144-590" and failure.reason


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
        ("x", SearchParams(mode=SearchMode.DATE_RANGE)),
        ("x", SearchParams(mode=SearchMode.DATE_RANGE, start_date=date(2024, 2, 1), end_date=date(2024, 1, 1))),
    ],
)
def test_incomplete_search_rejected(logged_in, label, params):
    _, _, searcher, _, session, case = logged_in
    with pytest.raises(InvalidSearchError):
        searcher.save_search(session, case.id, label, params)
    assert searcher.searches(session, case.id) == []


@pytest.mark.parametrize("params", [
    SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"),
    SearchParams(mode=SearchMode.CASE_NUMBER, case_number="20CVD006144-590"),
    SearchParams(mode=SearchMode.PARTY, first_name="Jane", last_name="Doe"),
])
@pytest.mark.parametrize("bounds", [{}, {"start_date": date(2024, 1, 1)}, {"end_date": date(2024, 12, 31)}])
def test_dates_optional_for_identifier_searches(logged_in, params, bounds):
    _, _, searcher, _, session, case = logged_in
    params = dataclasses.replace(params, **bounds)
    saved = searcher.save_search(session, case.id, "optional dates", params)
    assert searcher.searches(session, case.id) == [saved]
    assert saved.params == params


@pytest.mark.parametrize("bounds", [
    {"start_date": date(2024, 1, 1)},
    {"end_date": date(2024, 12, 31)},
])
def test_filing_date_only_search_allows_one_bound(logged_in, bounds):
    _, _, searcher, _, session, case = logged_in
    params = SearchParams(mode=SearchMode.DATE_RANGE, **bounds)
    assert searcher.save_search(session, case.id, "date search", params).params == params


@pytest.mark.parametrize("mode,criteria", [
    (SearchMode.PARTY, {"first_name": "Jane", "last_name": "Doe"}),
    (SearchMode.CASE_NUMBER, {"case_number": "20CVD006144-590"}),
])
@pytest.mark.parametrize("bounds", [
    {"dob_from": date(1980, 1, 2)},
    {"dob_to": date(1980, 1, 2)},
    {"dob_from": date(1980, 1, 2), "dob_to": date(1980, 1, 2)},
])
def test_birth_date_filters_round_trip(logged_in, mode, criteria, bounds):
    _, _, searcher, _, session, case = logged_in
    params = SearchParams(mode=mode, **criteria, **bounds)
    saved = searcher.save_search(session, case.id, "birth date", params)
    assert searcher.searches(session, case.id)[0].params == params == saved.params


@pytest.mark.parametrize("params,field", [
    (SearchParams(mode=SearchMode.ATTORNEY), "bar_number"),
    (SearchParams(mode=SearchMode.CASE_NUMBER), "case_number"),
    (SearchParams(mode=SearchMode.PARTY, first_name="Jane"), "last_name"),
    (SearchParams(mode=SearchMode.PARTY, last_name="Doe"), "first_name"),
    (SearchParams(mode=SearchMode.DATE_RANGE), "filing_dates"),
    (SearchParams(mode=SearchMode.ATTORNEY, bar_number="1", status="Bogus"), "status"),
    (SearchParams(mode=SearchMode.ATTORNEY, bar_number="1", start_date=date(2024, 2, 1), end_date=date(2024, 1, 1)), "filing_date_order"),
    (SearchParams(mode=SearchMode.PARTY, first_name="Jane", last_name="Doe", dob_from=date(1980, 2, 1), dob_to=date(1980, 1, 1)), "dob_order"),
    (SearchParams(mode=SearchMode.ATTORNEY, bar_number="1", dob_from=date(1980, 1, 1)), "dob_mode"),
    (SearchParams(mode=SearchMode.DATE_RANGE, start_date=date(2024, 1, 1), dob_to=date(1980, 1, 1)), "dob_mode"),
])
def test_invalid_search_identifies_the_field(logged_in, params, field):
    _, _, searcher, _, session, case = logged_in
    with pytest.raises(InvalidSearchError) as raised:
        searcher.save_search(session, case.id, "invalid search", params)
    assert raised.value.field == field
    assert searcher.searches(session, case.id) == []


def test_update_search_keeps_identity_and_history(saved):
    searcher, _, session, case, search = saved
    run = searcher.run(session, case.id, search.id)
    before = searcher.searches(session, case.id)[0]
    params = SearchParams(mode=SearchMode.PARTY, last_name="Doe", first_name="John", status="Pending")
    updated = searcher.update_search(session, case.id, search.id, "renamed", params, "DOE JOHN", PartyRole.DEFENDANT)
    assert (updated.id, updated.case_id, updated.created_at, updated.last_run_at) == (
        search.id, case.id, before.created_at, before.last_run_at)
    assert (updated.label, updated.params, updated.tracked_party, updated.tracked_party_role) == (
        "renamed", params, "DOE JOHN", PartyRole.DEFENDANT)
    assert searcher.searches(session, case.id) == [updated]
    assert searcher.runs(session, case.id, search.id) == [run]


def test_update_search_rejects_invalid_and_unknown(saved):
    searcher, _, session, case, search = saved
    with pytest.raises(InvalidSearchError):
        searcher.update_search(session, case.id, search.id, "", PARAMS)
    with pytest.raises(InvalidSearchError):
        searcher.update_search(session, case.id, search.id, "x", SearchParams(mode=SearchMode.CASE_NUMBER))
    assert searcher.searches(session, case.id) == [search]
    with pytest.raises(SearchNotFoundError):
        searcher.update_search(session, case.id, 999, "x", PARAMS)
    with pytest.raises(CaseNotFoundError):
        searcher.update_search(session, 999, search.id, "x", PARAMS)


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
    with pytest.raises(SessionExpiredError):
        searcher.open_debug_browser(forged)


@pytest.mark.parametrize("role", [PartyRole.PLAINTIFF, PartyRole.DEFENDANT, PartyRole.ATTORNEY])
def test_litigation_role_round_trips(logged_in, role):
    _, _, searcher, _, session, case = logged_in
    saved = searcher.save_search(session, case.id, "party search", PARAMS, "Jane Doe", role)
    assert saved.tracked_party_role is role
    assert searcher.searches(session, case.id) == [saved]
