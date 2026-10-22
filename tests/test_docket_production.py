"""Behaviour of ``ProductionDocketSearcher`` beyond the contract tests:
failure recording, CAPTCHA gating, docket printing. Driven through the
``FakePortal`` knobs, so these are production-only."""

from __future__ import annotations

from datetime import date
import logging
from pathlib import Path

import pytest

from contracts import (
    BrowserUnavailableError,
    CaptchaUnsolvedError,
    ChangeType,
    InvalidSearchError,
    PartyRole,
    PortalError,
    RootNotFoundError,
    SearchAbortedError,
    SearchMode,
    SearchParams,
    SearchRunStatus,
)
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionDocketSearcher
from src.features.docket import _parse_portal_date, _resolve_status
from src.features import docket as docket_module
from tests.docket_fake import FakePortal

PARAMS = SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345")
EVENT = ("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020 09:00 AM")


@pytest.fixture
def world(tmp_path: Path):
    db = tmp_path / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)
    cases = ProductionCaseRegistry(db, auth)
    portal = FakePortal()
    searcher = ProductionDocketSearcher(db, auth, cases, portal=portal)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    portal.publish("20CVD006144-590", style="HENSLEY V. CIONE", status="03/31/2026 · Pending",
                   filed_date=date(2020, 5, 1), judge="Culler, Jena", events=(EVENT,))
    search = searcher.save_search(session, case.id, "s", PARAMS)
    return searcher, portal, session, case, search


# --------------------------------------------------------------------------- #
# runs
# --------------------------------------------------------------------------- #


def test_open_debug_browser_uses_configured_endpoint_without_a_case(world, monkeypatch):
    searcher, _, session, _, _ = world
    endpoints = []
    monkeypatch.setattr(docket_module, "_ensure_debug_browser", lambda url, wait: endpoints.append((url, wait)))
    searcher._cdp_url = "http://127.0.0.1:9333"
    assert searcher.open_debug_browser(session) is None
    assert endpoints == [("http://127.0.0.1:9333", 30.0)]


@pytest.mark.parametrize("role", [PartyRole.PLAINTIFF, PartyRole.DEFENDANT, PartyRole.ATTORNEY])
def test_tracking_role_survives_reopening_database(world, tmp_path, role):
    searcher, portal, session, case, _ = world
    saved = searcher.save_search(session, case.id, "Jane's cases", PARAMS, "Jane Doe", role)
    reopened = ProductionDocketSearcher(tmp_path / "cases.db", searcher._auth, searcher._cases, portal=portal)
    try:
        assert reopened.searches(session, case.id)[-1] == saved
    finally:
        reopened._db.close()


def test_birth_filters_persist_and_reach_portal(world, tmp_path):
    searcher, portal, session, case, _ = world
    params = SearchParams(mode=SearchMode.PARTY, first_name="Jane", last_name="Doe",
                          dob_from=date(1980, 1, 2), dob_to=date(1980, 1, 2))
    saved = searcher.save_search(session, case.id, "Jane", params)
    reopened = ProductionDocketSearcher(tmp_path / "cases.db", searcher._auth, searcher._cases, portal=portal)
    try:
        assert reopened.searches(session, case.id)[-1].params == params
        reopened.run(session, case.id, saved.id)
        assert portal.searches_run[-1] == params
    finally:
        reopened._db.close()


def test_old_saved_search_without_birth_fields_still_loads(world):
    searcher, _, session, case, search = world
    # Original databases predate both optional birth-date keys.
    with searcher._db:
        searcher._db.execute("UPDATE docket_searches SET params_json = ? WHERE id = ?",
                             ('{"bar_number":"12345"}', search.id))
    assert searcher.searches(session, case.id)[0].params == PARAMS


def test_debug_browser_reuses_running_endpoint(monkeypatch):
    monkeypatch.setattr(docket_module, "_cdp_reachable", lambda url: True)
    monkeypatch.setattr(docket_module.subprocess, "Popen", lambda args: pytest.fail("Chrome already running"))
    docket_module._ensure_debug_browser("http://127.0.0.1:9333", 1.0)


def test_debug_browser_launches_dedicated_profile_and_portal(monkeypatch, tmp_path):
    reachable = iter([False, True])
    launches = []
    monkeypatch.setattr(docket_module, "_cdp_reachable", lambda url: next(reachable))
    monkeypatch.setattr(docket_module, "_find_chrome", lambda: "chrome.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(docket_module.subprocess, "Popen", lambda args: launches.append(args))
    monkeypatch.setattr(docket_module.time, "sleep", lambda seconds: None)
    docket_module._ensure_debug_browser("http://127.0.0.1:9333", 1.0)
    assert launches == [[
        "chrome.exe", "--remote-debugging-port=9333",
        f"--user-data-dir={tmp_path / 'pro-se-engine' / 'chrome-debug'}", docket_module.SEARCH_URL,
    ]]


@pytest.mark.parametrize("endpoint,chrome,launch_error", [
    ("http://remote.example:9222", "chrome.exe", None),
    ("http://127.0.0.1:9222", None, None),
    ("http://127.0.0.1:9222", "chrome.exe", OSError("launch failed")),
])
def test_debug_browser_unavailable_is_a_contract_error(monkeypatch, endpoint, chrome, launch_error):
    monkeypatch.setattr(docket_module, "_cdp_reachable", lambda url: False)
    monkeypatch.setattr(docket_module, "_find_chrome", lambda: chrome)

    def launch(args):
        if launch_error:
            raise launch_error
        pytest.fail("Unexpected Chrome launch")

    monkeypatch.setattr(docket_module.subprocess, "Popen", launch)
    with pytest.raises(BrowserUnavailableError):
        docket_module._ensure_debug_browser(endpoint, 0.0)


def test_browser_down_records_no_run(world):
    searcher, portal, session, case, search = world
    portal.browser_available = False
    with pytest.raises(BrowserUnavailableError):
        searcher.run(session, case.id, search.id)
    assert searcher.runs(session, case.id, search.id) == []


def test_portal_failure_records_failed_run_with_case_number(world, caplog):
    searcher, portal, session, case, search = world
    portal.publish("21CVD000001-590", status="Pending")
    portal.failing.add("21CVD000001-590")
    with caplog.at_level(logging.ERROR, logger="src.features.docket"):
        with pytest.raises(PortalError):
            searcher.run(session, case.id, search.id)
    (run,) = searcher.runs(session, case.id, search.id)
    assert run.status is SearchRunStatus.FAILED
    assert "21CVD000001-590" in run.error and run.finished_at is not None
    assert run.cases_seen == 1, "the case fetched before the failure stays persisted"
    assert [c.case_number for c in searcher.cases(session, case.id, search.id)] == ["20CVD006144-590"]
    assert not portal.connected, "the browser is released on failure"
    records = [record for record in caplog.records if record.exc_info]
    assert any("Docket case 21CVD000001-590" in record.message for record in records)
    assert any("Docket search run" in record.message for record in records)


def test_captcha_without_hook_fails_the_run(world):
    searcher, portal, session, case, search = world
    portal.captcha_pending = True
    with pytest.raises(CaptchaUnsolvedError):
        searcher.run(session, case.id, search.id)
    (run,) = searcher.runs(session, case.id, search.id)
    assert run.status is SearchRunStatus.FAILED


def test_captcha_hook_blocks_until_solved(world):
    searcher, portal, session, case, search = world
    portal.captcha_pending = True

    def solve() -> None:
        portal.captcha_pending = False

    run = searcher.run(session, case.id, search.id, on_captcha=solve)
    assert run.status is SearchRunStatus.COMPLETE and portal.captchas_solved == 1


def test_aborted_first_run_does_not_become_the_baseline(world):
    searcher, portal, session, case, search = world
    portal.publish("21CVD000001-590", status="Pending")
    calls = iter([False, False, True])  # search, first case, then stop
    with pytest.raises(SearchAbortedError):
        searcher.run(session, case.id, search.id, stop=lambda: next(calls))
    assert len(searcher.cases(session, case.id, search.id)) == 1, "an aborted run keeps what it got"
    run = searcher.run(session, case.id, search.id)
    assert run.changes_found == 0, "the first complete run is the baseline"
    portal.update("21CVD000001-590", status="Disposed")
    run = searcher.run(session, case.id, search.id)
    assert {c.change_type for c in searcher.changes(session, case.id, run.id)} == {ChangeType.STATUS}


def test_status_date_prefix_is_stripped_and_dates_parsed(world):
    searcher, portal, session, case, search = world
    searcher.run(session, case.id, search.id)
    (rec,) = searcher.cases(session, case.id, search.id)
    assert rec.status == "Pending" and rec.filed_date == date(2020, 5, 1)
    assert rec.events[0].event_date == date(2020, 5, 1) and rec.events[0].created_text == "05/01/2020 09:00 AM"


def test_every_field_change_is_typed(world):
    searcher, portal, session, case, search = world
    searcher.run(session, case.id, search.id)
    portal.update("20CVD006144-590", style="X V. Y", case_type="CVD", filed_date=date(2020, 6, 1),
                  location="Wake", judge="Someone Else")
    run = searcher.run(session, case.id, search.id)
    changes = searcher.changes(session, case.id, run.id)
    assert [c.change_type for c in changes] == [
        ChangeType.STYLE, ChangeType.CASE_TYPE, ChangeType.FILED_DATE, ChangeType.LOCATION, ChangeType.JUDGE
    ]
    filed = next(c for c in changes if c.change_type is ChangeType.FILED_DATE)
    assert (filed.old_value, filed.new_value) == ("2020-05-01", "2020-06-01")


def test_interrupted_run_is_failed_on_next_start(tmp_path: Path, world):
    searcher, portal, session, case, search = world
    portal.failing.add("20CVD006144-590")
    with pytest.raises(PortalError):
        searcher.run(session, case.id, search.id)
    searcher._db.execute("UPDATE docket_runs SET status = 'running', finished_at = NULL")  # simulate a crash
    searcher._db.commit()
    reopened = ProductionDocketSearcher(tmp_path / "cases.db", searcher._auth, searcher._cases, portal=portal)
    (run,) = reopened.runs(session, case.id, search.id)
    assert run.status is SearchRunStatus.FAILED and run.error == "interrupted" and run.finished_at is not None


def test_unknown_status_rejected_and_labels_resolve(world):
    searcher, portal, session, case, search = world
    with pytest.raises(InvalidSearchError):
        searcher.save_search(session, case.id, "x", SearchParams(mode=SearchMode.ATTORNEY, bar_number="1", status="Bogus"))
    saved = searcher.save_search(session, case.id, "x", SearchParams(mode=SearchMode.ATTORNEY, bar_number="1", status="Pending"))
    assert saved.params.status == "Pending", "params round-trip as given; the code is resolved at portal time"
    assert _resolve_status("pending") == _resolve_status("PEND") == "PEND" and _resolve_status("") == ""
    assert _parse_portal_date("5/1/2020") == date(2020, 5, 1) and _parse_portal_date("not a date") is None


# --------------------------------------------------------------------------- #
# docket printing
# --------------------------------------------------------------------------- #


def test_print_dockets_skips_a_case_that_already_has_a_docket(world, tmp_path: Path):
    searcher, portal, session, case, search = world
    dest = tmp_path / "out"
    with pytest.raises(RootNotFoundError):
        searcher.print_dockets(session, case.id, search.id, str(dest))
    dest.mkdir()

    result = searcher.print_dockets(session, case.id, search.id, str(dest))
    case_dir = dest / "Case No. 20CVD006144-590" / "Docket"
    files = sorted(p.name for p in case_dir.glob("*.pdf"))
    assert (result.saved, result.failed, result.dest_folder) == (1, 0, str(dest))
    assert result.finished_at.tzinfo is not None
    assert len(files) == 1 and files[0].endswith(" Case No. 20CVD006144-590 Docket.pdf")
    assert (case_dir / files[0]).read_bytes().startswith(b"%PDF-")

    portal.update("20CVD006144-590", status="Disposed")
    again = searcher.print_dockets(session, case.id, search.id, str(dest))
    assert (again.saved, again.failed) == (0, 0), "an existing docket PDF skips printing while filings are checked"
    assert sorted(p.name for p in case_dir.glob("*.pdf")) == files
    assert not portal.connected

    (case_dir / files[0]).unlink()
    forced = searcher.print_dockets(session, case.id, search.id, str(dest))
    assert forced.saved == 1 and len(list(case_dir.glob("*.pdf"))) == 1, "deleting the PDF forces a re-print"
    assert searcher.runs(session, case.id, search.id) == [], "printing records no run"


def test_print_dockets_counts_failures_and_honours_stop(world, tmp_path: Path):
    searcher, portal, session, case, search = world
    portal.publish("21CVD000001-590", status="Pending")
    portal.failing.add("21CVD000001-590")
    ticks = []
    result = searcher.print_dockets(session, case.id, search.id, str(tmp_path), on_progress=ticks.append)
    assert (result.saved, result.failed) == (1, 1)
    assert ticks and {t.phase for t in ticks} == {"download"}
    with pytest.raises(SearchAbortedError):
        searcher.print_dockets(session, case.id, search.id, str(tmp_path), stop=lambda: True)
    assert not portal.connected


def test_document_download_failure_logs_traceback(world, tmp_path: Path, caplog):
    searcher, portal, session, case, search = world
    portal.publish_document("20CVD006144-590", "document-1", "motion.pdf", b"%PDF-1.4\n%%EOF")
    portal.document_failures.add("document-1")
    with caplog.at_level(logging.ERROR, logger="src.features._docket_files"):
        searcher.print_dockets(session, case.id, search.id, str(tmp_path))
    records = [record for record in caplog.records if record.exc_info]
    assert any("Document motion.pdf failed for case 20CVD006144-590" in record.message for record in records)
