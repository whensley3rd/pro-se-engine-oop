"""The Playwright portal's page parsing and CAPTCHA gate, driven by a stub
page: no browser, no network. The live form/results flow cannot be tested
here; this covers the pure-Python half of ``_PlaywrightPortal``."""

from __future__ import annotations

from datetime import date

import pytest

from contracts import BrowserUnavailableError, CaptchaUnsolvedError, PortalError
from src.features.docket import _PlaywrightPortal, _ResultRow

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
