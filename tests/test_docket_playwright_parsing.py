"""The Playwright portal's form filling, page parsing and CAPTCHA gate,
driven by stub pages: no browser, no network."""

from __future__ import annotations

from datetime import date
import logging
from pathlib import Path

import pytest

from contracts import BrowserUnavailableError, CaptchaUnsolvedError, PortalError, SearchMode, SearchParams
from src.features.docket import _PlaywrightPortal, _ResultRow, _NO_RESULTS_JS, _VALIDATION_MESSAGES_JS
from src.features import docket as docket_module

CASE = "20CVD006144-590"
EVENT_BLOCK = "05/01/2020\nComplaint\n⎙\nIndex # 1\nFiled By: Plaintiff\nCreated: 05/01/2020 09:00 AM"
ORDER_BLOCK = "03/02/2021\nOrder\nIndex # 2\nJudicial Officer: Culler, Jena\nCreated: 03/02/2021 10:00 AM"
HEARINGS_TEXT = "Hearings\n04/01/2021 Motion Hearing\nJudicial Officer: CULLER, JENA\nResult: Held"


class _Visible:
    def is_visible(self) -> bool:
        return True


class _StubPage:
    """Just enough of Playwright's ``Page`` for the parsers and the CAPTCHA check."""

    def __init__(self, title: str = "Register of Actions", label_values=None, hearings_text: str = "",
                 event_texts=(), visible=()):
        self._title = title
        self._label_values = label_values or {}
        self._hearings_text = hearings_text
        self._event_texts = list(event_texts)
        self._visible = set(visible)
        self.visited: list[str] = []

    def title(self) -> str:
        return self._title

    def evaluate(self, expression: str, arg=None):
        if "Financial Information" in expression:
            return True  # a fully loaded case page
        if ".roa-label" in expression:
            return self._label_values
        if "#hearings" in expression:
            return self._hearings_text
        if ".roa-event-info-event" in expression:
            return self._event_texts
        return None

    def query_selector(self, selector: str):
        return _Visible() if selector in self._visible else None

    def goto(self, url: str, **_kwargs) -> None:
        self.visited.append(url)

    def wait_for_selector(self, *_args, **_kwargs) -> None:
        return None

    def wait_for_load_state(self, *_args, **_kwargs) -> None:
        return None


def _portal(page: _StubPage, on_captcha=None) -> _PlaywrightPortal:
    portal = _PlaywrightPortal("http://127.0.0.1:1", delay_range=(0.0, 0.0))
    portal._SETTLE_EXTRA_S = 0.0
    portal._page = page
    portal._on_captcha = on_captcha
    portal._rows = {CASE: _ResultRow(CASE, "https://portal-nc.tylertech.cloud/app/RegisterOfActions/?id=x",
                                     style="HENSLEY V. CIONE", filed_date="05/01/2020", case_type="CVD",
                                     status="Pending", location="Mecklenburg")}
    return portal


def test_fetch_case_parses_labels_judge_and_events():
    page = _StubPage(
        label_values={"Case\xa0Status:": "03/31/2026 · Pending", "Filed on:": "05/01/2020", "Location:": "Mecklenburg"},
        hearings_text=HEARINGS_TEXT,
        event_texts=[EVENT_BLOCK, EVENT_BLOCK, ORDER_BLOCK],  # the portal renders each event twice
    )
    detail = _portal(page).fetch_case(CASE)
    assert page.visited == ["https://portal-nc.tylertech.cloud/app/RegisterOfActions/?id=x"]
    assert (detail.style, detail.case_type, detail.location) == ("HENSLEY V. CIONE", "CVD", "Mecklenburg")
    assert detail.status == "03/31/2026 · Pending", "raw portal text; the searcher strips the date"
    assert detail.judge == "CULLER, JENA"
    assert len(detail.events) == 2, "duplicate Index # blocks collapse to one event"
    first, second = detail.events
    assert (first.index, first.event_date, first.description, first.filing_party, first.created_text) == (
        "1", date(2020, 5, 1), "Complaint", "Plaintiff", "05/01/2020 09:00 AM"
    )
    assert (second.index, second.judicial_officer, second.description) == ("2", "Culler, Jena", "Order")


def test_fetch_case_falls_back_to_result_row_values():
    detail = _portal(_StubPage()).fetch_case(CASE)
    assert (detail.status, detail.filed_date, detail.events, detail.judge) == ("Pending", "05/01/2020", (), "")


def test_unknown_case_and_disconnected_portal():
    with pytest.raises(PortalError):
        _portal(_StubPage()).fetch_case("nope")
    portal = _PlaywrightPortal("http://127.0.0.1:1")
    with pytest.raises(BrowserUnavailableError):
        portal.fetch_case(CASE)


def test_captcha_page_needs_the_human():
    page = _StubPage(title="Human Verification")
    with pytest.raises(CaptchaUnsolvedError):
        _portal(page).fetch_case(CASE)

    def solve() -> None:
        page._title = "Smart Search - Portal"

    solved = _portal(page, on_captcha=solve)
    assert solved.fetch_case(CASE).case_number == CASE

    stuck = _portal(_StubPage(title="Human Verification"), on_captcha=lambda: None)
    with pytest.raises(CaptchaUnsolvedError):
        stuck.fetch_case(CASE)


def test_captcha_detected_by_container_too():
    page = _StubPage(visible={"#captcha-container"})
    with pytest.raises(CaptchaUnsolvedError):
        _portal(page).fetch_case(CASE)


def test_silent_challenge_that_never_clears_is_a_portal_error():
    page = _StubPage(visible={"#challenge-container"})
    portal = _portal(page)
    with pytest.raises(PortalError):
        portal._wait_out_silent_challenge(page, wait_s=0.0)


class _ReloadingPage(_StubPage):
    def __init__(self, *, title_failures=(), goto_failures=(), **kwargs):
        super().__init__(**kwargs)
        self.title_failures = list(title_failures)
        self.goto_failures = list(goto_failures)
        self.load_waits = 0

    def title(self):
        if self.title_failures:
            raise RuntimeError(self.title_failures.pop(0))
        return super().title()

    def goto(self, url, **kwargs):
        super().goto(url, **kwargs)
        if self.goto_failures:
            raise RuntimeError(self.goto_failures.pop(0))

    def wait_for_load_state(self, *args, **kwargs):
        self.load_waits += 1


_RELOAD_ERROR = "Page.title: Execution context was destroyed, most likely because of a navigation"
_INTERRUPTED_ERROR = 'Page.goto: Navigation to "case" is interrupted by another navigation to "redirect"'


def test_reload_during_captcha_probe_recovers_and_still_requires_human():
    page = _ReloadingPage(title="Human Verification", title_failures=[_RELOAD_ERROR])
    prompts = []

    def solve():
        prompts.append(True)
        page._title = "Register of Actions"

    assert _portal(page, on_captcha=solve).fetch_case(CASE).case_number == CASE
    assert prompts == [True] and page.load_waits == 2


def test_repeated_reload_during_captcha_probe_is_bounded():
    page = _ReloadingPage(title_failures=[_RELOAD_ERROR] * 4)
    with pytest.raises(PortalError, match="Execution context was destroyed"):
        _portal(page).fetch_case(CASE)
    assert page.load_waits == 2 and len(page.title_failures) == 1


@pytest.mark.parametrize("error,exception", [
    ("Target page, context or browser has been closed", BrowserUnavailableError),
    ("unexpected transport failure", PortalError),
])
def test_captcha_probe_does_not_retry_closed_browser_or_unrelated_errors(error, exception):
    page = _ReloadingPage(title_failures=[error])
    with pytest.raises(exception):
        _portal(page).fetch_case(CASE)
    assert page.load_waits == 0


def test_interrupted_case_navigation_retries_only_the_collected_case_url():
    page = _ReloadingPage(goto_failures=[_INTERRUPTED_ERROR])
    assert _portal(page).fetch_case(CASE).case_number == CASE
    assert len(page.visited) == 2 and page.visited[0] == page.visited[1]
    assert page.load_waits == 1


@pytest.mark.parametrize("errors,attempts", [
    ([_INTERRUPTED_ERROR] * 3, 2),
    (["net::ERR_ACCESS_DENIED"], 1),
])
def test_case_navigation_retry_is_bounded_and_keeps_failures_visible(errors, attempts):
    page = _ReloadingPage(goto_failures=errors)
    with pytest.raises(PortalError):
        _portal(page).fetch_case(CASE)
    assert len(page.visited) == attempts


class _FormField(_Visible):
    def __init__(self, page, field_id):
        self.page = page
        self.field_id = field_id

    def fill(self, value):
        self.page.filled[self.field_id] = value

    def click(self):
        self.page.submitted = True


class _SearchPage(_StubPage):
    def __init__(self):
        super().__init__(title="Smart Search - Portal")
        self.filled = {}
        self.cleared_ids = []
        self.submitted = False
        self.no_results = True
        self.validation_messages = []
        self.screenshots = []

    def evaluate(self, expression, arg=None):
        if expression == _NO_RESULTS_JS:
            return self.no_results
        if expression == _VALIDATION_MESSAGES_JS:
            return self.validation_messages
        if "let cleared = 0" in expression:
            self.cleared_ids = arg[0]
            return 0
        if "const widget" in expression:
            return "set"
        return []

    def query_selector(self, selector):
        if selector.startswith("[id='"):
            return _FormField(self, selector[5:-2])
        if selector in ("#caseCriteria_NameFirst", "#caseCriteria_NameLast", "#caseCriteria_SearchCriteria", "#btnSSSubmit"):
            return _FormField(self, selector[1:])
        return None

    def wait_for_function(self, *_args, **_kwargs):
        pass

    def wait_for_url(self, *_args, **_kwargs):
        pass

    def screenshot(self, *, path, full_page):
        self.screenshots.append((path, full_page))
        Path(path).write_bytes(b"screenshot")

    def wait_for_selector(self, selector, **_kwargs):
        if selector == "#Grid, a.caseLink, .party-card":
            raise TimeoutError()  # A successful submission with zero matching cases.


@pytest.mark.parametrize("params,expected", [
    (SearchParams(mode=SearchMode.PARTY, first_name="Jane", last_name="Doe",
                  dob_from=date(1980, 1, 2), dob_to=date(1980, 1, 2)),
     {"caseCriteria_NameFirst": "Jane", "caseCriteria_NameLast": "Doe",
      "caseCriteria.DOBFrom": "01/02/1980", "caseCriteria.DOBTo": "01/02/1980"}),
    (SearchParams(mode=SearchMode.CASE_NUMBER, case_number=CASE, dob_from=date(1980, 1, 2)),
     {"caseCriteria_SearchCriteria": CASE, "caseCriteria.DOBFrom": "01/02/1980"}),
    (SearchParams(mode=SearchMode.CASE_NUMBER, case_number=CASE, dob_to=date(1980, 1, 2)),
     {"caseCriteria_SearchCriteria": CASE, "caseCriteria.DOBTo": "01/02/1980"}),
    (SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"),
     {"caseCriteria_SearchCriteria": "12345"}),
    (SearchParams(mode=SearchMode.PARTY, first_name="Jane", last_name="Doe"),
     {"caseCriteria_NameFirst": "Jane", "caseCriteria_NameLast": "Doe"}),
    (SearchParams(mode=SearchMode.DATE_RANGE, start_date=date(2024, 1, 1)),
     {"caseCriteria.FileDateStart": "01/01/2024"}),
    (SearchParams(mode=SearchMode.DATE_RANGE, end_date=date(2024, 12, 31)),
     {"caseCriteria.FileDateEnd": "12/31/2024"}),
])
def test_search_fills_only_supplied_date_filters(params, expected):
    page = _SearchPage()
    assert _portal(page).search(params).case_numbers == ()
    assert page.submitted
    assert page.filled == expected
    assert {"caseCriteria.DOBFrom", "caseCriteria.DOBTo"} <= set(page.cleared_ids)


def test_missing_results_are_not_silently_reported_as_zero_matches(tmp_path, monkeypatch, caplog):
    screenshot = tmp_path / "search.png"
    monkeypatch.setattr(docket_module, "_search_screenshot_path", lambda: screenshot)
    page = _SearchPage()
    page.no_results = False
    with caplog.at_level(logging.INFO, logger="src.features.docket"):
        with pytest.raises(PortalError, match="search_results_timeout"):
            _portal(page).search(SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"))
    assert screenshot.read_bytes() == b"screenshot"
    assert page.screenshots == [(str(screenshot), True)]


def test_zero_matches_logs_and_saves_screenshot(tmp_path, monkeypatch, caplog):
    screenshot = tmp_path / "no-matches.png"
    monkeypatch.setattr(docket_module, "_search_screenshot_path", lambda: screenshot)
    page = _SearchPage()
    with caplog.at_level(logging.INFO, logger="src.features.docket"):
        collection = _portal(page).search(SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"))
    assert collection.case_numbers == ()
    assert "no validation summary" in caplog.text
    assert screenshot.read_bytes() == b"screenshot"


def test_no_results_logs_validation_and_saves_screenshot(tmp_path, monkeypatch, caplog):
    screenshot = tmp_path / "rejected-search.png"
    monkeypatch.setattr(docket_module, "_search_screenshot_path", lambda: screenshot)
    page = _SearchPage()
    page.validation_messages = ["Please enter a case number."]
    with caplog.at_level(logging.WARNING, logger="src.features.docket"):
        with pytest.raises(PortalError, match="portal rejected the search"):
            _portal(page).search(SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"))
    assert "Please enter a case number." in caplog.text
    assert screenshot.read_bytes() == b"screenshot"
    assert page.screenshots == [(str(screenshot), True)]
