"""Fake court portal for the docket contract tests.

One object plays both roles the ``DOCKET_IMPLEMENTATIONS`` builder needs: the
``_Portal`` transport the production searcher drives, and the controller the
tests use (``publish`` / ``update``). Knobs for production-specific tests:
``browser_available``, ``captcha_pending`` and ``failing``.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date

from contracts import (
    BrowserUnavailableError,
    CaptchaCallback,
    CaptchaUnsolvedError,
    DocketEvent,
    PortalError,
    SearchMode,
    SearchParams,
)
from src.features.docket import _CaseDetail, _Portal


def _portal_date(value: date | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, date):
        return value.strftime("%m/%d/%Y")
    return value


def _event(item) -> DocketEvent:
    if isinstance(item, DocketEvent):
        return item
    index, event_date, description, filing_party, judicial_officer, created_text = item
    return DocketEvent(index, event_date, description, filing_party, judicial_officer, created_text)


class FakePortal(_Portal):
    def __init__(self) -> None:
        self._cases: dict[str, _CaseDetail] = {}
        self._order: list[str] = []
        self._on_captcha: CaptchaCallback | None = None
        self.connected = False
        self.browser_available = True   # False: connect raises BrowserUnavailableError
        self.captcha_pending = False    # True: the next search shows a CAPTCHA until the hook runs
        self.failing: set[str] = set()  # case numbers whose fetch / print raises PortalError
        self.captchas_solved = 0
        self.searches_run: list[SearchParams] = []

    # ------------------------------------------------------------------ #
    # Controller surface (tests)
    # ------------------------------------------------------------------ #

    def publish(
        self,
        case_number: str,
        *,
        style: str = "",
        case_type: str = "",
        status: str = "",
        filed_date: date | str | None = None,
        location: str = "",
        judge: str = "",
        events=(),
    ) -> None:
        self._cases[case_number] = _CaseDetail(
            case_number=case_number,
            style=style,
            case_type=case_type,
            status=status,
            filed_date=_portal_date(filed_date),
            location=location,
            judge=judge,
            events=tuple(_event(e) for e in events),
        )
        if case_number not in self._order:
            self._order.append(case_number)

    def update(self, case_number: str, **fields) -> None:
        if "filed_date" in fields:
            fields["filed_date"] = _portal_date(fields["filed_date"])
        if "events" in fields:
            fields["events"] = tuple(_event(e) for e in fields["events"])
        self._cases[case_number] = dataclasses.replace(self._cases[case_number], **fields)

    def unpublish(self, case_number: str) -> None:
        self._cases.pop(case_number)
        self._order.remove(case_number)

    # ------------------------------------------------------------------ #
    # Transport surface (ProductionDocketSearcher)
    # ------------------------------------------------------------------ #

    def connect(self, on_captcha: CaptchaCallback | None) -> None:
        if not self.browser_available:
            raise BrowserUnavailableError("fake browser is down")
        self._on_captcha = on_captcha
        self.connected = True

    def close(self) -> None:
        self.connected = False

    def search(self, params: SearchParams) -> list[str]:
        self._require_connected()
        self.searches_run.append(params)
        if self.captcha_pending:
            if self._on_captcha is None:
                raise CaptchaUnsolvedError()
            self._on_captcha()
            self.captchas_solved += 1
            if self.captcha_pending:
                raise CaptchaUnsolvedError()
        if params.mode is SearchMode.CASE_NUMBER:
            return [n for n in self._order if n == params.case_number]
        return list(self._order)

    def fetch_case(self, case_number: str) -> _CaseDetail:
        self._require_connected()
        if case_number in self.failing:
            raise PortalError(f"fake portal failed on {case_number}")
        try:
            return self._cases[case_number]
        except KeyError:
            raise PortalError(f"{case_number} is not published") from None

    def print_docket(self, case_number: str) -> bytes:
        detail = self.fetch_case(case_number)
        body = json.dumps(dataclasses.asdict(detail), default=str, sort_keys=True)
        return b"%PDF-1.4\n%fake docket\n" + body.encode("utf-8")

    def _require_connected(self) -> None:
        if not self.connected:
            raise BrowserUnavailableError("fake portal is not connected")
