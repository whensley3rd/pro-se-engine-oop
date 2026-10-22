"""SQLite-backed implementation of ``contracts.DocketSearcher``.

Ported from ``pro-se-litigation-engine/app/scraper.py`` (saved searches, runs,
change detection, docket printing). Two halves:

* ``ProductionDocketSearcher`` owns storage, validation, the run loop and the
  diff. It reaches the court portal only through the private ``_Portal`` seam,
  so the contract tests drive it with a fake portal.
* ``_PlaywrightPortal`` owns the browser connection, form and case pages;
  ``_ResultCollector`` owns scoped outer/inner results navigation. Form and
  nested-grid selectors come from the saved portal templates; pager ownership
  also uses Kendo widget metadata. The current live outer pager still needs
  verification. Register of Actions selectors come from the working scraper
  and are marked ``(scraper)`` where they appear.

Litigation rules that carry over: the portal is read-only, CAPTCHA is never
automated (the ``on_captcha`` hook blocks until a human solves it), and the
first run of a search is a silent baseline.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import random
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from threading import Event, Lock
from typing import Any

from contracts import (
    DOCKET_PHASE_CASE,
    DOCKET_PHASE_DOWNLOAD,
    DOCKET_PHASE_SEARCH,
    BrowserUnavailableError,
    CaptchaCallback,
    CaptchaUnsolvedError,
    CaseRecord,
    CaseRegistry,
    ChangeRecord,
    ChangeType,
    DocketError,
    DocketEvent,
    DocketPrintFailure,
    DocketPrintResult,
    DocketSearcher,
    InvalidSearchError,
    IncompleteCollectionError,
    PartyRole,
    PortalError,
    Progress,
    ProgressCallback,
    RootNotFoundError,
    RunNotFoundError,
    SavedSearch,
    SearchAbortedError,
    SearchMode,
    SearchNotFoundError,
    SearchParams,
    SearchRun,
    SearchRunStatus,
    Session,
    StopCheck,
    StorageError,
    UserAuthenticator,
)

from src.features._docket_pagination import _Collection, _ResultCollector, _ResultRow
from src.features._docket_files import (
    CASE_FILE_INDEX, _CaseFileIndex, _CaseInfo, _DocumentPayload, _FilingBatch, _PortalDocument,
)
from src.features._docket_store import _VersionedFileStore

# --------------------------------------------------------------------------- #
# Portal facts (reference/portal/README.md, captured 2026-10-04)
# --------------------------------------------------------------------------- #

PORTAL_HOST = "https://portal-nc.tylertech.cloud"
PORTAL_BASE = f"{PORTAL_HOST}/Portal"
SEARCH_URL = f"{PORTAL_BASE}/Home/Dashboard/29"  # Smart Search (scraper)
DEFAULT_CDP_URL = "http://127.0.0.1:9222"

#: ``caseCriteria_CaseStatus`` combobox, (Text, Value), copied from
#: ``smart_search_form_excerpt.html``. ``SearchParams.status`` may be either side.
CASE_STATUSES: tuple[tuple[str, str], ...] = (
    ("Active Reopened", "AR"),
    ("Adjudicated Incompetent", "AINC"),
    ("Administrative Closure", "ADMC"),
    ("ADR - Alternative Dispute Resolution", "ADR"),
    ("Appealed", "APL"),
    ("Appealed - Appellate", "APTAP"),
    ("Archived", "ARCV"),
    ("Closed", "CLO"),
    ("Competency Restored", "CR"),
    ("Complete", "CMP"),
    ("Completed", "COMP"),
    ("Consolidated", "CNSLD"),
    ("Disposed", "DIS"),
    ("Disposed - Clerk of Superior Court", "DCLER"),
    ("Disposed - Discontinued", "DDISC"),
    ("Disposed - Dismissal on Order of the Court", "DCTDS"),
    ("Disposed - Final Judgment No Trial", "DFJNT"),
    ("Disposed - Other", "DOTHR"),
    ("Disposed - Post Disposition Activity", "DPOST"),
    ("Disposed - Trial by Judge", "DTRJU"),
    ("Disposed - Trial by Jury", "DTRJR"),
    ("Disposed - Trial by Magistrate", "DTRMG"),
    ("Disposed - Voluntary Dismissal", "DVOLD"),
    ("Filed", "FIL"),
    ("Inactive", "INA"),
    ("Incompetent to Stand Trial (Incapable to Proceed)", "IST"),
    ("Inpatient Involuntarily Committed", "IIC"),
    ("IVC: No Longer Meets Criteria", "IVCNLMC"),
    ("IVC: Signed Voluntary", "IVCSV"),
    ("Match", "MATCH"),
    ("No Match", "NM"),
    ("Not Complete", "NC"),
    ("Not Guilty by Reason of Insanity", "NGRI"),
    ("Outpatient Commitment Dangerous", "OCD"),
    ("Pending", "PEND"),
    ("Pending - Reported to DMV", "PRTDMV"),
    ("Pending Expungement", "PE"),
    ("Received", "RCV"),
    ("Rejected", "RJCT"),
    ("Remanded", "REM"),
    ("Removal of Mental Health Bar", "RMHB"),
    ("Reopened", "REOP"),
    ("Return to SBI", "RTSBI"),
    ("Small Claims Appeal", "SCA"),
    ("SPC Index Conversion", "SIC"),
    ("Stayed", "STAY"),
    ("Substance Abuse Commitment", "SAC"),
    ("Transfer of SPC File", "TSPC"),
    ("Transfer to Another County", "TTAC"),
    ("Transferred to Superior Court", "TTSC"),
    ("Transferred to Superior Court - Juvenile", "TTSCJ"),
    ("Transferred to US District Court", "TTUSDC"),
    ("Trial De Novo", "ATDN"),
    ("Unserved", "US"),
    ("Verified", "VRF"),
    ("Voluntarily Dismissed with Leave", "VL"),
    ("Will/Codicil for Safekeeping Withdrawn", "WCSW"),
)

#: ``caseCriteria_SearchBy`` combobox values (smart_search_form_excerpt.html).
_SEARCH_BY = {
    SearchMode.ATTORNEY: "AttorneyBarNumber",
    SearchMode.CASE_NUMBER: "CaseNumber",
    SearchMode.PARTY: "PartyName",
    SearchMode.DATE_RANGE: "SmartSearch",
}

_STATUS_DATE_PREFIX = re.compile(r"^\d{2}/\d{2}/\d{4}\s*[·\xa0\s]+")  # "03/31/2026 · Pending" (scraper)
_PORTAL_DATE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})")
from core.fsname import ILLEGAL as _WIN_ILLEGAL
_MULTI_SPACE = re.compile(r"\s+")
_log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS docket_searches (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id            INTEGER NOT NULL,
    label              TEXT    NOT NULL,
    mode               TEXT    NOT NULL,
    params_json        TEXT    NOT NULL,
    tracked_party      TEXT    NOT NULL DEFAULT '',
    tracked_party_role TEXT    NOT NULL DEFAULT '',
    created_at         TEXT    NOT NULL,
    last_run_at        TEXT
);
CREATE TABLE IF NOT EXISTS docket_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id     INTEGER NOT NULL REFERENCES docket_searches(id) ON DELETE CASCADE,
    started_at    TEXT    NOT NULL,
    finished_at   TEXT,
    status        TEXT    NOT NULL,
    cases_seen    INTEGER NOT NULL DEFAULT 0,
    changes_found INTEGER NOT NULL DEFAULT 0,
    error         TEXT    NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS docket_cases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id     INTEGER NOT NULL REFERENCES docket_searches(id) ON DELETE CASCADE,
    case_number   TEXT    NOT NULL,
    style         TEXT    NOT NULL DEFAULT '',
    case_type     TEXT    NOT NULL DEFAULT '',
    status        TEXT    NOT NULL DEFAULT '',
    filed_date    TEXT    NOT NULL DEFAULT '',
    location      TEXT    NOT NULL DEFAULT '',
    judge         TEXT    NOT NULL DEFAULT '',
    events_json   TEXT    NOT NULL DEFAULT '[]',
    first_seen_at TEXT    NOT NULL,
    last_seen_at  TEXT    NOT NULL,
    UNIQUE (search_id, case_number)
);
CREATE TABLE IF NOT EXISTS docket_changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES docket_runs(id) ON DELETE CASCADE,
    case_number TEXT    NOT NULL,
    change_type TEXT    NOT NULL,
    old_value   TEXT    NOT NULL DEFAULT '',
    new_value   TEXT    NOT NULL DEFAULT '',
    detected_at TEXT    NOT NULL
);
"""

_SEARCH_COLUMNS = "id, case_id, label, mode, params_json, tracked_party, tracked_party_role, created_at, last_run_at"
_RUN_COLUMNS = "id, search_id, started_at, finished_at, status, cases_seen, changes_found, error"
_CASE_COLUMNS = (
    "id, search_id, case_number, style, case_type, status, filed_date, location, judge, events_json,"
    " first_seen_at, last_seen_at"
)
_CHANGE_COLUMNS = "id, run_id, case_number, change_type, old_value, new_value, detected_at"

#: Scalar fields diffed between runs, in the order their changes are recorded.
_FIELD_CHANGES = (
    ("style", ChangeType.STYLE),
    ("case_type", ChangeType.CASE_TYPE),
    ("status", ChangeType.STATUS),
    ("filed_date", ChangeType.FILED_DATE),
    ("location", ChangeType.LOCATION),
    ("judge", ChangeType.JUDGE),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tick(on_progress: ProgressCallback | None, phase: str, done: int, total: int, current: str = "") -> None:
    if on_progress:
        on_progress(Progress(phase, done, total, current))


def _search_screenshot_path() -> Path:
    log_file = next(
        (Path(handler.baseFilename) for handler in logging.getLogger().handlers
         if isinstance(handler, logging.FileHandler)),
        None,
    )
    directory = log_file.parent if log_file is not None else Path(tempfile.gettempdir()) / "pro-se-engine"
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return directory / f"docket-search-{timestamp}.png"


def _resolve_status(text: str) -> str | None:
    """Portal code for a status label or code; ``None`` when unknown, ``""`` for empty."""
    if not text or not text.strip():
        return ""
    needle = text.strip().lower()
    for label, code in CASE_STATUSES:
        if needle in (label.lower(), code.lower()):
            return code
    return None


def _parse_portal_date(text: str) -> date | None:
    """``MM/DD/YYYY`` (the portal) or ISO ``YYYY-MM-DD`` to a date; anything else is ``None``."""
    text = (text or "").strip()
    if not text:
        return None
    m = _PORTAL_DATE.match(text)
    if m:
        month, day, year = (int(g) for g in m.groups())
        try:
            return date(year, month, day)
        except ValueError:
            return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _sanitize(text: str) -> str:
    return _MULTI_SPACE.sub(" ", _WIN_ILLEGAL.sub(" ", text)).strip()


# --------------------------------------------------------------------------- #
# The portal seam
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _CaseDetail:
    """One case as the portal shows it, before normalisation: ``status`` and
    ``filed_date`` are the portal's own text."""

    case_number: str
    style: str = ""
    case_type: str = ""
    status: str = ""
    filed_date: str = ""
    location: str = ""
    judge: str = ""
    events: tuple[DocketEvent, ...] = ()


class _Portal(ABC):
    """What the searcher needs from the court portal. ``connect`` is called
    once per run with that run's CAPTCHA hook; ``search`` must precede
    ``fetch_case`` / ``print_docket`` for the case numbers it returned."""

    @abstractmethod
    def connect(self, on_captcha: CaptchaCallback | None) -> None:
        """Raises ``BrowserUnavailableError``."""

    @abstractmethod
    def close(self) -> None:
        """Release the browser; never raises."""

    @abstractmethod
    def search(self, params: SearchParams, on_progress: ProgressCallback | None = None,
               stop: StopCheck | None = None) -> _Collection:
        """Discovered cases in portal order, de-duplicated, plus pagination issue.

        Progress and cancellation callbacks also cover pagination. An issue
        returns the discovered subset for the caller to process before raising.

        Raises ``PortalError``, ``CaptchaUnsolvedError``, ``BrowserUnavailableError``.
        """

    @abstractmethod
    def fetch_case(self, case_number: str) -> _CaseDetail:
        """Register of Actions of one case from the last ``search``. Same exceptions."""

    @abstractmethod
    def print_docket(self, case_number: str) -> bytes:
        """The Register of Actions as PDF bytes. Same exceptions."""

    @abstractmethod
    def iter_documents(self, case_number: str, on_progress: ProgressCallback | None = None,
                       stop: StopCheck | None = None):
        """Yield original documents while their current-page handles remain valid.
        Failed/uncertain enumeration raises PortalError or IncompleteCollectionError.
        """

    @abstractmethod
    def download_document(self, document: _PortalDocument, stop: StopCheck | None = None) -> _DocumentPayload:
        """Authenticated original bytes, never a printed viewer."""


# --------------------------------------------------------------------------- #
# The searcher
# --------------------------------------------------------------------------- #


class ProductionDocketSearcher(DocketSearcher):
    """Saved searches, runs, change detection and docket printing on SQLite.

    Args:
        db_path: Database file, normally the one the authenticator uses.
            Tables are prefixed ``docket_`` so they coexist with the case
            registry's ``cases`` table.
        authenticator: Kept for parity with the other features; sessions are
            validated through ``cases.get_case`` before any other check.
        cases: Resolves the case (``CaseNotFoundError``).
        portal: The portal transport. ``None`` means a Playwright portal on
            ``cdp_url`` is built when a run starts; tests inject a fake.
        cdp_url: Chrome DevTools endpoint of the human's debug browser.
        delay_range: Seconds to wait between case pages (politeness), as in
            the original scraper's ``scrape_delay_min/max`` settings.
        recover_interrupted_runs: Perform startup recovery. The worker factory
            disables this for per-job instances so opening a worker cannot
            mark another live operation interrupted.

    The legacy ``check_same_thread=False`` setting is retained. Background
    workers own separate service graphs/connections; that setting alone is
    not sufficient to safely share the authenticator and case registry.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        portal: _Portal | None = None,
        cdp_url: str = DEFAULT_CDP_URL,
        delay_range: tuple[float, float] = (5.0, 10.0),
        *,
        recover_interrupted_runs: bool = True,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._portal = portal
        self._cdp_url = cdp_url
        self._delay_range = delay_range
        try:
            self._db = sqlite3.connect(str(db_path), check_same_thread=False)
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(_SCHEMA)
            if recover_interrupted_runs:
                with self._db:  # a run left RUNNING by a crashed process can never finish
                    self._db.execute(
                        "UPDATE docket_runs SET status = ?, finished_at = ?, error = ? WHERE status = ?",
                        (SearchRunStatus.FAILED.value, _now().isoformat(), "interrupted", SearchRunStatus.RUNNING.value),
                    )
        except sqlite3.Error as exc:
            if hasattr(self, "_db"):
                self._close()
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract: saved searches
    # ------------------------------------------------------------------ #

    def open_debug_browser(self, session: Session) -> None:
        self._auth.current_user(session)
        _ensure_debug_browser(self._cdp_url, 30.0)

    def save_search(
        self,
        session: Session,
        case_id: int,
        label: str,
        params: SearchParams,
        tracked_party: str = "",
        tracked_party_role: PartyRole = PartyRole.NONE,
    ) -> SavedSearch:
        self._cases.get_case(session, case_id)
        _validate_search(label, params)
        created = _now()
        row_id = self._write(
            "INSERT INTO docket_searches (case_id, label, mode, params_json, tracked_party, tracked_party_role,"
            " created_at, last_run_at) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                case_id, label.strip(), SearchMode(params.mode).value, _dump_params(params),
                tracked_party.strip(), PartyRole(tracked_party_role).value, created.isoformat(),
            ),
        )
        return self._search(case_id, row_id)

    def searches(self, session: Session, case_id: int) -> list[SavedSearch]:
        self._cases.get_case(session, case_id)
        rows = self._query(f"SELECT {_SEARCH_COLUMNS} FROM docket_searches WHERE case_id = ? ORDER BY id", (case_id,))
        return [_search_from_row(row) for row in rows]

    def update_search(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        label: str,
        params: SearchParams,
        tracked_party: str = "",
        tracked_party_role: PartyRole = PartyRole.NONE,
    ) -> SavedSearch:
        self._get_search(session, case_id, search_id)
        _validate_search(label, params)
        self._write(
            "UPDATE docket_searches SET label = ?, mode = ?, params_json = ?, tracked_party = ?,"
            " tracked_party_role = ? WHERE id = ? AND case_id = ?",
            (
                label.strip(), SearchMode(params.mode).value, _dump_params(params), tracked_party.strip(),
                PartyRole(tracked_party_role).value, search_id, case_id,
            ),
        )
        return self._search(case_id, search_id)

    def delete_search(self, session: Session, case_id: int, search_id: int) -> None:
        self._get_search(session, case_id, search_id)
        self._write("DELETE FROM docket_searches WHERE id = ?", (search_id,))  # runs, cases, changes cascade

    # ------------------------------------------------------------------ #
    # Contract: runs
    # ------------------------------------------------------------------ #

    def run(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> SearchRun:
        search = self._get_search(session, case_id, search_id)
        portal = self._portal_for_run()
        portal.connect(on_captcha)  # BrowserUnavailableError here records nothing
        run_id = self._write(
            "INSERT INTO docket_runs (search_id, started_at, status) VALUES (?, ?, ?)",
            (search_id, _now().isoformat(), SearchRunStatus.RUNNING.value),
        )
        seen = changes = 0
        detail_failures: list[str] = []
        try:
            _check_stop(stop)
            _tick(on_progress, DOCKET_PHASE_SEARCH, 0, 0)
            collection = portal.search(search.params, on_progress, stop)
            numbers = collection.case_numbers
            total = len(numbers)
            _tick(on_progress, DOCKET_PHASE_SEARCH, total, total)
            baseline = not self._has_complete_run(search_id)
            for i, number in enumerate(numbers):
                _check_stop(stop)
                _tick(on_progress, DOCKET_PHASE_CASE, i, total, number)
                try:
                    detail = portal.fetch_case(number)
                except (PortalError, BrowserUnavailableError) as exc:
                    _log.exception("Docket case %s failed during a search run", number)
                    if collection.issue and isinstance(exc, PortalError):
                        detail_failures.append(number)
                        continue
                    if isinstance(exc, PortalError):
                        raise PortalError(f"{number}: {exc}") from exc
                    raise
                changes += self._store_case(search_id, run_id, detail, baseline)
                seen += 1
            _tick(on_progress, DOCKET_PHASE_CASE, total, total)
            _check_stop(stop)
            if collection.issue:
                issue = collection.issue
                reason = issue.reason
                if detail_failures:
                    reason += ";case_fetch_failed=" + ",".join(detail_failures)
                raise IncompleteCollectionError(issue.scope, issue.page, reason, diagnostics=issue.diagnostics)
        except SearchAbortedError:
            self._finish_run(run_id, SearchRunStatus.ABORTED, seen, changes)
            raise
        except IncompleteCollectionError as exc:
            _log.exception("Docket search run %s was incomplete", run_id)
            self._finish_run(run_id, SearchRunStatus.FAILED, seen, changes, str(exc))
            raise IncompleteCollectionError(exc.scope, exc.page, exc.reason, run=self._run(run_id), diagnostics=exc.diagnostics) from exc
        except (PortalError, CaptchaUnsolvedError, BrowserUnavailableError) as exc:
            _log.exception("Docket search run %s failed", run_id)
            self._finish_run(run_id, SearchRunStatus.FAILED, seen, changes, str(exc))
            raise
        except Exception as exc:
            _log.exception("Docket search run %s failed", run_id)
            self._finish_run(run_id, SearchRunStatus.FAILED, seen, changes, str(exc))
            raise
        finally:
            portal.close()
        self._finish_run(run_id, SearchRunStatus.COMPLETE, seen, changes)
        self._write("UPDATE docket_searches SET last_run_at = ? WHERE id = ?", (_now().isoformat(), search_id))
        return self._run(run_id)

    def cases(self, session: Session, case_id: int, search_id: int) -> list[CaseRecord]:
        self._get_search(session, case_id, search_id)
        rows = self._query(
            f"SELECT {_CASE_COLUMNS} FROM docket_cases WHERE search_id = ? ORDER BY case_number", (search_id,)
        )
        return [_case_from_row(row) for row in rows]

    def runs(self, session: Session, case_id: int, search_id: int) -> list[SearchRun]:
        self._get_search(session, case_id, search_id)
        rows = self._query(f"SELECT {_RUN_COLUMNS} FROM docket_runs WHERE search_id = ? ORDER BY id DESC", (search_id,))
        return [_run_from_row(row) for row in rows]

    def changes(self, session: Session, case_id: int, run_id: int) -> list[ChangeRecord]:
        self._cases.get_case(session, case_id)
        owned = self._query(
            "SELECT 1 FROM docket_runs r JOIN docket_searches s ON s.id = r.search_id WHERE r.id = ? AND s.case_id = ?",
            (run_id, case_id),
        )
        if not owned:
            raise RunNotFoundError(run_id)
        rows = self._query(f"SELECT {_CHANGE_COLUMNS} FROM docket_changes WHERE run_id = ? ORDER BY id", (run_id,))
        return [_change_from_row(row) for row in rows]

    # ------------------------------------------------------------------ #
    # Contract: docket printing
    # ------------------------------------------------------------------ #

    def print_dockets(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        dest_folder: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> DocketPrintResult:
        search = self._get_search(session, case_id, search_id)
        dest = Path(dest_folder)
        if not dest.is_dir():
            raise RootNotFoundError(dest_folder)
        portal = self._portal_for_run()
        portal.connect(on_captcha)
        saved = failed = present = 0
        failures: list[DocketPrintFailure] = []
        cases_found = 0
        index = _CaseFileIndex(dest / CASE_FILE_INDEX)
        filings = _FilingBatch(index)
        collection = _Collection()
        today = datetime.now().strftime("%Y-%m-%d")  # local date: a file name for the human, not a timestamp
        try:
            _check_stop(stop)
            collection = portal.search(search.params, on_progress, stop)
            total = cases_found = len(collection.rows)
            error = None
            for outcome in self._print_cases(portal, collection.rows, dest, today, index,
                                             on_progress, stop, on_captcha):
                case_saved, case_present, case_failures, batch, case_error = outcome
                saved += case_saved
                present += case_present
                failed += len(case_failures)
                failures.extend(case_failures)
                filings.results.update(batch.results)
                filings.issues.extend(batch.issues)
                filings.pagination_error = filings.pagination_error or batch.pagination_error
                error = error or case_error
            if error:
                raise error
            _tick(on_progress, DOCKET_PHASE_DOWNLOAD, total, total)
            _check_stop(stop)
        except DocketError as exc:
            if not isinstance(exc, SearchAbortedError):
                _log.exception("Docket download run failed for search %s", search_id)
            exc.print_result = DocketPrintResult(search_id, str(dest), saved, failed, _now(),
                                                 filings.report(False), present, tuple(failures), cases_found)
            raise
        except Exception:
            _log.exception("Docket download run failed for search %s", search_id)
            raise
        finally:
            portal.close()
        result = DocketPrintResult(search_id=search_id, dest_folder=str(dest), saved=saved, failed=failed,
                                   finished_at=_now(), filings=filings.report(collection.issue is None), already_present=present,
                                   failures=tuple(failures), cases_found=cases_found)
        if collection.issue:
            raise collection.issue.exception(print_result=result)
        if filings.pagination_error:
            issue = filings.pagination_error
            raise IncompleteCollectionError(issue.scope, issue.page, issue.reason, print_result=result,
                                            diagnostics=issue.diagnostics)
        if filings.issues:
            first = filings.issues[0]
            raise IncompleteCollectionError(first.scope or "documents", first.page, first.reason, print_result=result)
        return result

    _CASE_WORKERS = 3

    @staticmethod
    def _print_case(portal, row, dest, today, index, on_progress, stop, on_captcha, owned=False):
        filings = _FilingBatch(index)
        saved = present = 0
        failures = []
        error = None
        try:
            _check_stop(stop)
            if owned:
                portal.connect(on_captcha)
            _check_stop(stop)
            number = row.case_number
            clean = _sanitize(number)
            folder = dest / f"Case No. {clean}"
            case = _CaseInfo(row.location, row.style, row.data_url)
            if _has_docket_pdf(folder / "Docket"):
                present = 1
            else:
                try:
                    data = portal.print_docket(number)
                    docket = _save_versioned(folder / "Docket", f"{today} Case No. {clean} Docket.pdf",
                                             _DOCKET_PDF_GLOB, data)
                    if docket is not None:
                        saved = 1
                        filings.index_docket(number, case, docket, _VersionedFileStore.digest(data))
                except (PortalError, BrowserUnavailableError) as exc:
                    _log.exception("Docket print failed for case %s", number)
                    failures.append(DocketPrintFailure(number, str(exc) or type(exc).__name__))
            # Independent resume: existing dockets never suppress discovery.
            filings.process(portal, number, folder, on_progress, stop, case)
        except BaseException as exc:
            error = exc
        finally:
            if owned:
                portal.close()
        return saved, present, failures, filings, error

    def _print_cases(self, portal, rows, dest, today, index, on_progress, stop, on_captcha):
        factory = getattr(portal, "_case_portal", None)
        if factory is None:
            for i, row in enumerate(rows):
                _check_stop(stop)
                _tick(on_progress, DOCKET_PHASE_DOWNLOAD, i, len(rows), row.case_number)
                outcome = self._print_case(portal, row, dest, today, index, on_progress, stop, on_captcha)
                yield outcome
                if outcome[-1]:
                    return
            return

        cancelled = Event()
        captcha_lock, progress_lock = Lock(), Lock()

        def stopped():
            return cancelled.is_set() or bool(stop and stop())

        def progress(tick):
            if on_progress:
                with progress_lock:
                    on_progress(tick)

        def captcha():
            with captcha_lock:
                _check_stop(stopped)
                on_captcha()
                _check_stop(stopped)

        remaining = iter(rows)
        with ThreadPoolExecutor(max_workers=self._CASE_WORKERS) as pool:
            pending = set()

            def submit():
                if stopped():
                    return
                row = next(remaining, None)
                if row is None:
                    return
                pending.add(pool.submit(self._print_case, factory(row), row, dest, today, index,
                                        progress, stopped, captcha if on_captcha else None, True))

            for _ in range(self._CASE_WORKERS):
                submit()
            completed = 0
            while pending:
                ready, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in ready:
                    outcome = future.result()
                    if outcome[-1]:
                        cancelled.set()
                    yield outcome
                    completed += 1
                if not cancelled.is_set():
                    try:
                        _tick(progress, DOCKET_PHASE_DOWNLOAD, completed, len(rows))
                    except BaseException as exc:
                        cancelled.set()
                        yield 0, 0, [], _FilingBatch(index), exc
                    for _ in ready:
                        submit()

    # ------------------------------------------------------------------ #
    # Private: lookups
    # ------------------------------------------------------------------ #

    def _portal_for_run(self) -> _Portal:
        if self._portal is not None:
            return self._portal
        return _PlaywrightPortal(self._cdp_url, self._delay_range)

    def _get_search(self, session: Session, case_id: int, search_id: int) -> SavedSearch:
        self._cases.get_case(session, case_id)
        return self._search(case_id, search_id)

    def _search(self, case_id: int, search_id: int) -> SavedSearch:
        rows = self._query(
            f"SELECT {_SEARCH_COLUMNS} FROM docket_searches WHERE id = ? AND case_id = ?", (search_id, case_id)
        )
        if not rows:
            raise SearchNotFoundError(search_id)
        return _search_from_row(rows[0])

    def _run(self, run_id: int) -> SearchRun:
        rows = self._query(f"SELECT {_RUN_COLUMNS} FROM docket_runs WHERE id = ?", (run_id,))
        return _run_from_row(rows[0])

    def _has_complete_run(self, search_id: int) -> bool:
        rows = self._query(
            "SELECT 1 FROM docket_runs WHERE search_id = ? AND status = ? LIMIT 1",
            (search_id, SearchRunStatus.COMPLETE.value),
        )
        return bool(rows)

    # ------------------------------------------------------------------ #
    # Private: storing and diffing
    # ------------------------------------------------------------------ #

    def _store_case(self, search_id: int, run_id: int, detail: _CaseDetail, baseline: bool) -> int:
        """Upsert the case as just seen and, unless this run is the baseline,
        record every difference from the previous snapshot. Returns the number
        of changes recorded. One transaction per case, so an aborted run keeps
        what it got."""
        new = _normalise(detail)
        now = _now().isoformat()
        try:
            with self._db:
                old_rows = self._db.execute(
                    "SELECT style, case_type, status, filed_date, location, judge, events_json"
                    " FROM docket_cases WHERE search_id = ? AND case_number = ?",
                    (search_id, detail.case_number),
                ).fetchall()
                self._db.execute(
                    "INSERT INTO docket_cases (search_id, case_number, style, case_type, status, filed_date,"
                    " location, judge, events_json, first_seen_at, last_seen_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(search_id, case_number) DO UPDATE SET style = excluded.style,"
                    " case_type = excluded.case_type, status = excluded.status, filed_date = excluded.filed_date,"
                    " location = excluded.location, judge = excluded.judge, events_json = excluded.events_json,"
                    " last_seen_at = excluded.last_seen_at",
                    (search_id, detail.case_number, *(new[k] for k, _ in _FIELD_CHANGES), new["events_json"], now, now),
                )
                if baseline:
                    return 0
                if not old_rows:
                    diffs = [(ChangeType.NEW_CASE, "", detail.case_number)]
                else:
                    old = dict(zip((k for k, _ in _FIELD_CHANGES), old_rows[0][:6]))
                    old["events_json"] = old_rows[0][6]
                    diffs = [(kind, old[k], new[k]) for k, kind in _FIELD_CHANGES if old[k] != new[k]]
                    if old["events_json"] != new["events_json"]:
                        diffs.append((ChangeType.EVENTS, old["events_json"], new["events_json"]))
                self._db.executemany(
                    "INSERT INTO docket_changes (run_id, case_number, change_type, old_value, new_value, detected_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    [(run_id, detail.case_number, kind.value, old_v, new_v, now) for kind, old_v, new_v in diffs],
                )
                return len(diffs)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _finish_run(self, run_id: int, status: SearchRunStatus, seen: int, changes: int, error: str = "") -> None:
        self._write(
            "UPDATE docket_runs SET finished_at = ?, status = ?, cases_seen = ?, changes_found = ?, error = ?"
            " WHERE id = ?",
            (_now().isoformat(), status.value, seen, changes, error, run_id),
        )

    # ------------------------------------------------------------------ #
    # Private: storage plumbing
    # ------------------------------------------------------------------ #

    def _close(self) -> None:
        """Release a worker-owned connection after the portal has detached."""
        self._db.close()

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
# Private: validation, normalisation, (de)serialisation
# --------------------------------------------------------------------------- #


def _check_stop(stop: StopCheck | None) -> None:
    if stop and stop():
        raise SearchAbortedError()


def _validate_search(label: str, params: SearchParams) -> None:
    if not label or not label.strip():
        raise InvalidSearchError("label")
    try:
        mode = SearchMode(params.mode)
    except ValueError as exc:
        raise InvalidSearchError("mode") from exc
    if mode is SearchMode.ATTORNEY and not params.bar_number.strip():
        raise InvalidSearchError("bar_number")
    if mode is SearchMode.CASE_NUMBER and not params.case_number.strip():
        raise InvalidSearchError("case_number")
    if mode is SearchMode.PARTY and not params.last_name.strip():
        raise InvalidSearchError("last_name")
    if mode is SearchMode.PARTY and not params.first_name.strip():
        raise InvalidSearchError("first_name")  # the portal refuses a party search without one (README, 2026-10-04)
    if mode is SearchMode.DATE_RANGE and params.start_date is None and params.end_date is None:
        raise InvalidSearchError("filing_dates")
    if params.start_date and params.end_date and params.start_date > params.end_date:
        raise InvalidSearchError("filing_date_order")
    if params.dob_from and params.dob_to and params.dob_from > params.dob_to:
        raise InvalidSearchError("dob_order")
    if (params.dob_from or params.dob_to) and mode not in (SearchMode.PARTY, SearchMode.CASE_NUMBER):
        raise InvalidSearchError("dob_mode")
    if _resolve_status(params.status) is None:
        raise InvalidSearchError("status")


def _normalise(detail: _CaseDetail) -> dict[str, str]:
    """Storage form of a portal snapshot: stripped strings, ISO filed date
    (``""`` when the portal text is not a date), canonical events JSON."""
    status = _STATUS_DATE_PREFIX.sub("", detail.status or "").strip()
    filed = _parse_portal_date(detail.filed_date)
    return {
        "style": (detail.style or "").strip(),
        "case_type": (detail.case_type or "").strip(),
        "status": status,
        "filed_date": filed.isoformat() if filed else "",
        "location": (detail.location or "").strip(),
        "judge": (detail.judge or "").strip(),
        "events_json": _dump_events(detail.events),
    }


def _dump_events(events: tuple[DocketEvent, ...]) -> str:
    return json.dumps(
        [
            {
                "index": e.index,
                "event_date": e.event_date.isoformat() if e.event_date else "",
                "description": e.description,
                "filing_party": e.filing_party,
                "judicial_officer": e.judicial_officer,
                "created_text": e.created_text,
            }
            for e in events
        ],
        ensure_ascii=False,
        sort_keys=True,
    )


def _load_events(text: str) -> tuple[DocketEvent, ...]:
    return tuple(
        DocketEvent(
            index=item.get("index", ""),
            event_date=_parse_portal_date(item.get("event_date", "")),
            description=item.get("description", ""),
            filing_party=item.get("filing_party", ""),
            judicial_officer=item.get("judicial_officer", ""),
            created_text=item.get("created_text", ""),
        )
        for item in json.loads(text or "[]")
    )


def _dump_params(params: SearchParams) -> str:
    return json.dumps(
        {
            "bar_number": params.bar_number,
            "case_number": params.case_number,
            "first_name": params.first_name,
            "last_name": params.last_name,
            "start_date": params.start_date.isoformat() if params.start_date else None,
            "end_date": params.end_date.isoformat() if params.end_date else None,
            "status": params.status,
            "dob_from": params.dob_from.isoformat() if params.dob_from else None,
            "dob_to": params.dob_to.isoformat() if params.dob_to else None,
        },
        sort_keys=True,
    )


def _load_params(mode: str, text: str) -> SearchParams:
    data = json.loads(text)
    return SearchParams(
        mode=SearchMode(mode),
        bar_number=data.get("bar_number", ""),
        case_number=data.get("case_number", ""),
        first_name=data.get("first_name", ""),
        last_name=data.get("last_name", ""),
        start_date=date.fromisoformat(data["start_date"]) if data.get("start_date") else None,
        end_date=date.fromisoformat(data["end_date"]) if data.get("end_date") else None,
        status=data.get("status", ""),
        dob_from=date.fromisoformat(data["dob_from"]) if data.get("dob_from") else None,
        dob_to=date.fromisoformat(data["dob_to"]) if data.get("dob_to") else None,
    )


def _search_from_row(row: tuple) -> SavedSearch:
    row_id, case_id, label, mode, params_json, party, role, created, last_run = row
    return SavedSearch(
        id=int(row_id),
        case_id=int(case_id),
        label=label,
        params=_load_params(mode, params_json),
        tracked_party=party,
        tracked_party_role=PartyRole(role),
        created_at=datetime.fromisoformat(created),
        last_run_at=datetime.fromisoformat(last_run) if last_run else None,
    )


def _run_from_row(row: tuple) -> SearchRun:
    row_id, search_id, started, finished, status, seen, changes, error = row
    return SearchRun(
        id=int(row_id),
        search_id=int(search_id),
        started_at=datetime.fromisoformat(started),
        finished_at=datetime.fromisoformat(finished) if finished else None,
        status=SearchRunStatus(status),
        cases_seen=int(seen),
        changes_found=int(changes),
        error=error or "",
    )


def _case_from_row(row: tuple) -> CaseRecord:
    row_id, search_id, number, style, case_type, status, filed, location, judge, events_json, first, last = row
    return CaseRecord(
        id=int(row_id),
        search_id=int(search_id),
        case_number=number,
        style=style,
        case_type=case_type,
        status=status,
        filed_date=_parse_portal_date(filed),
        location=location,
        judge=judge,
        events=_load_events(events_json),
        first_seen_at=datetime.fromisoformat(first),
        last_seen_at=datetime.fromisoformat(last),
    )


def _change_from_row(row: tuple) -> ChangeRecord:
    row_id, run_id, number, kind, old_v, new_v, detected = row
    return ChangeRecord(
        id=int(row_id),
        run_id=int(run_id),
        case_number=number,
        change_type=ChangeType(kind),
        old_value=old_v or "",
        new_value=new_v or "",
        detected_at=datetime.fromisoformat(detected),
    )


_DOCKET_PDF_GLOB = "* Case No. * Docket*.pdf"


def _has_docket_pdf(folder: Path) -> bool:
    """Whether ``folder`` already holds a printed docket (``_DOCKET_PDF_GLOB``).
    A printed PDF carries timestamps, so bytes cannot tell an unchanged docket
    from a changed one; the contract therefore skips the case outright."""
    try:
        return folder.is_dir() and any(folder.glob(_DOCKET_PDF_GLOB))
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _save_versioned(folder: Path, name: str, pattern: str, data: bytes) -> Path | None:
    """Write ``data`` as ``folder/name`` unless a file matching ``pattern`` in
    the folder already has identical bytes. A name collision with different
    bytes gets `` v02``, `` v03``... (``filestore.save_pdf_bytes``). Returns
    the path written, or ``None`` when an identical file was already there."""
    try:
        return _VersionedFileStore(folder).save(name, data, pattern=pattern)
    except OSError as exc:
        raise StorageError(str(exc)) from exc


# --------------------------------------------------------------------------- #
# Private: the Playwright portal
# --------------------------------------------------------------------------- #


_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

#: How the WAF pages announce themselves (reference/portal/waf_*.html) plus
#: the generic indicators the original scraper checked (scraper).
_CAPTCHA_TITLE_WORDS = ("captcha", "human verification", "verify")
_CAPTCHA_SELECTORS = (
    "#captcha-container",  # waf_human_verification_page.html
    "#amzn-captcha-verify-button",
    "button[id*='captcha']",
    "iframe[src*='recaptcha']",
    "iframe[src*='hcaptcha']",
    ".g-recaptcha",
    "#captcha",
    "input[name='captcha']",
)
_SILENT_CHALLENGE_SELECTOR = "#challenge-container"  # waf_silent_challenge_page.html; reloads on its own

# Text inputs the scraper fills; ids from smart_search_form_excerpt.html. The
# portal restores the previous search, so anything not cleared would be
# resubmitted with the next one.
_MANAGED_TEXT_IDS = (
    "caseCriteria_SearchCriteria", "caseCriteria_NameLast", "caseCriteria_NameFirst",
    "caseCriteria_NameMiddle", "caseCriteria.FileDateStart", "caseCriteria.FileDateEnd",
    "caseCriteria.DOBFrom", "caseCriteria.DOBTo",
)
_MANAGED_COMBO_IDS = ("caseCriteria_CaseType", "caseCriteria_CaseStatus")

_CLEAR_FIELDS_JS = """([textIds, comboIds]) => {
    let cleared = 0;
    for (const id of textIds) {
        const el = document.getElementById(id);
        if (el && el.value) {
            el.value = "";
            el.dispatchEvent(new Event("input", {bubbles: true}));
            el.dispatchEvent(new Event("change", {bubbles: true}));
            cleared++;
        }
    }
    if (window.jQuery) {
        for (const id of comboIds) {
            const w = jQuery("#" + id).data("kendoComboBox");
            if (w && w.value()) { w.value(""); w.trigger("change"); cleared++; }
        }
    }
    return cleared;
}"""

_SET_COMBO_JS = """([selector, value]) => {
    const input = document.querySelector(selector);
    if (!input || !window.jQuery) return "no-jquery-or-input";
    const widget = jQuery(input).data("kendoComboBox");
    if (!widget) return "no-widget";
    if (widget.value() === value) return "already";
    widget.value(value);
    widget.trigger("change");
    return "set";
}"""

_VALIDATION_MESSAGES_JS = """() => Array.from(
    document.querySelectorAll('[data-valmsg-summary="true"] li')
).map(li => li.textContent.trim()).filter(t => t)"""

_NO_RESULTS_JS = r"""() => Array.from(
    document.querySelectorAll('.k-nodata, .k-no-data, #Grid .k-pager-info')
).some(el => /no (records|results|items)|0\s*[-–]\s*0\s+of\s+0/i.test(el.textContent))"""

# Register of Actions page (scraper): there is no saved source for it. These
# selectors and patterns are exactly what the working scraper used.
_ROA_LABEL_SELECTOR = ".roa-label"
# "Financial Information" is the last section Tyler renders on a case page;
# once its heading is on the page the sections above it have loaded.
_CASE_PAGE_END_JS = r"""() => /^\s*Financial Information\s*$/im.test(document.body ? document.body.innerText : '')"""
# Live: cases with no fees (e.g. 21CVS002048-910) have no Financial Information
# section at all; their page ends at Dispositions. Those are settled once the
# section cards are present, nothing is loading, and the page stops changing.
_CASE_PAGE_SIGNATURE_JS = r"""() => {
    const body = document.body;
    if (!body) return null;
    const busy = !!document.querySelector('[aria-busy="true"]') ||
        Array.from(document.querySelectorAll('.k-loading-mask, md-progress-circular, md-progress-linear'))
            .some(el => el.getClientRects().length);
    return {sections: document.querySelectorAll('.roa-section-header').length, busy,
            signature: body.innerText.length + ':' + body.getElementsByTagName('*').length};
}"""
_ROA_SECTIONS = ("#case-events", "#hearings")
# Live portal: the id is on the section title bar and rows are in the sibling
# .roa-section-content; older markup nests the rows under the id itself.
_ROA_SECTION_READY = ("{sec} ~ .roa-section-content .roa-event-info, {sec} ~ .roa-section-content .roa-pad-0, "
                      "{sec} .roa-event-info, {sec} .roa-pad-0")
_ROA_LABEL_VALUES_JS = """() => {
    const labels = Array.from(document.querySelectorAll('.roa-label'));
    const values = Array.from(document.querySelectorAll('.roa-value'));
    const out = {};
    labels.forEach((l, i) => {
        const k = l.innerText.trim();
        if (k && !(k in out) && values[i]) out[k] = values[i].innerText.trim();
    });
    return out;
}"""
_ROA_HEARINGS_TEXT_JS = """() => {
    const h = document.querySelector('#hearings');
    const section = h && h.closest('md-card, section');
    return section ? section.innerText : '';
}"""
_ROA_EVENT_TEXTS_JS = """() => Array.from(
    document.querySelectorAll('.roa-event-info-event')
).map(d => d.innerText.trim())"""
_JUDGE_RE = re.compile(r"Judicial Officer:\s*([A-Z][A-Z ,\.]+)")
_EVENT_INDEX_RE = re.compile(r"Index\s*#\s*(\d+)")
_EVENT_DATE_LINE_RE = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")
_EVENT_CREATED_RE = re.compile(r"Created[:\s]+(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}\s*(?:AM|PM))", re.I)
_EVENT_FILED_BY_RE = re.compile(r"^Filed\s+By:\s*(.*)$", re.I)
_EVENT_OFFICER_RE = re.compile(r"^Judicial Officer:\s*(.*)$", re.I)
_EVENT_META_LINE_RES = (
    re.compile(r"^Created[:\s]", re.I),
    re.compile(r"^Index\s*#", re.I),
)

# Print control on the ROA page (scraper): any visible Print link/button,
# preferring one whose label mentions "all"; CDP print of the page otherwise.
_PRINT_CONTROL_SELECTOR = (
    "a[title*='rint'], button[title*='rint'], a[aria-label*='rint'], button[aria-label*='rint'],"
    " a:has-text('Print'), button:has-text('Print')"
)
_NEUTER_PRINT_JS = "window.print = function(){}"


def _cdp_reachable(cdp_url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=timeout):
            return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _find_chrome() -> str | None:
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else "",
        shutil.which("chrome") or "",
        shutil.which("google-chrome") or "",
    ]
    return next((c for c in candidates if c and os.path.exists(c)), None)


def _ensure_debug_browser(cdp_url: str, wait_s: float) -> None:
    """Start Chrome with remote debugging on the portal page when nothing
    answers on ``cdp_url``. Only a local endpoint is auto-started, with the
    dedicated profile the original ``scripts/chrome-debug.bat`` used."""
    if _cdp_reachable(cdp_url):
        return
    parsed = urllib.parse.urlparse(cdp_url)
    if (parsed.hostname or "") not in _LOCAL_HOSTS or not parsed.port:
        raise BrowserUnavailableError(cdp_url)
    exe = _find_chrome()
    if not exe:
        raise BrowserUnavailableError("chrome.exe not found")
    profile = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "pro-se-engine", "chrome-debug")
    try:
        subprocess.Popen([exe, f"--remote-debugging-port={parsed.port}", f"--user-data-dir={profile}", SEARCH_URL])
    except OSError as exc:
        raise BrowserUnavailableError(str(exc)) from exc
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if _cdp_reachable(cdp_url):
            time.sleep(1.5)  # let the first tab finish opening
            return
        time.sleep(0.5)
    raise BrowserUnavailableError(cdp_url)


def _is_browser_closed(exc: BaseException) -> bool:
    """Playwright reports a closed tab/context/browser as 'Target page,
    context or browser has been closed'."""
    return "has been closed" in str(exc)


def _is_navigation_transition(exc: BaseException) -> bool:
    """Only retry the browser lifecycle failures observed during portal reloads."""
    text = str(exc).lower()
    return "execution context was destroyed" in text or (
        "navigation" in text and "is interrupted by another navigation" in text
    )


class _PlaywrightPortal(_Portal):
    """Drives the human's debug Chrome over CDP. One instance per run."""

    # Case page wait (see _wait_for_case_page).
    _SETTLE_EXTRA_S = 3.0
    _SETTLE_QUIET_S = 5.0
    _SETTLE_MAX_S = 45.0
    _SETTLE_POLL_S = 0.25

    def __init__(self, cdp_url: str, delay_range: tuple[float, float] = (5.0, 10.0), launch_wait_s: float = 30.0) -> None:
        self._cdp_url = cdp_url
        self._delay_range = delay_range
        self._launch_wait_s = launch_wait_s
        self._on_captcha: CaptchaCallback | None = None
        self._pw: Any = None
        self._browser: Any = None
        self._ctx: Any = None
        self._page: Any = None
        self._timeout_error: type[Exception] = TimeoutError
        self._rows: dict[str, _ResultRow] = {}
        self._pages_opened = 0
        self._case_settled = True
        self._owns_page = False

    def _case_portal(self, row):
        """A worker connects and owns its tab; no Playwright object crosses threads."""
        portal = _PlaywrightPortal(self._cdp_url, self._delay_range, self._launch_wait_s)
        portal._rows = {row.case_number: row}
        portal._owns_page = True
        return portal

    # ------------------------------------------------------------------ #
    # _Portal
    # ------------------------------------------------------------------ #

    def connect(self, on_captcha: CaptchaCallback | None) -> None:
        self._on_captcha = on_captcha
        try:
            from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright
        except ImportError as exc:
            raise BrowserUnavailableError("playwright is not installed") from exc
        self._timeout_error = PWTimeout
        _ensure_debug_browser(self._cdp_url, self._launch_wait_s)
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.connect_over_cdp(self._cdp_url)
            contexts = self._browser.contexts
            self._ctx = contexts[0] if contexts else self._browser.new_context()
            if self._owns_page:
                self._page = self._ctx.new_page()
            else:
                pages = self._ctx.pages
                portal_pages = [p for p in pages if "tylertech" in (p.url or "")]  # prefer the portal tab
                self._page = portal_pages[0] if portal_pages else (pages[0] if pages else self._ctx.new_page())
        except Exception as exc:
            self.close()
            raise BrowserUnavailableError(str(exc)) from exc

    def close(self) -> None:
        pw, self._pw = self._pw, None
        if self._owns_page and self._page is not None:
            try:
                self._page.close()
            except Exception:
                pass
        self._browser = self._ctx = self._page = None
        if pw is not None:
            try:
                pw.stop()
            except Exception:  # the browser stays the human's; a failed detach changes nothing
                pass

    def search(self, params: SearchParams, on_progress: ProgressCallback | None = None,
               stop: StopCheck | None = None) -> _Collection:
        return self._guarded(self._do_search, params, on_progress, stop)

    def fetch_case(self, case_number: str) -> _CaseDetail:
        return self._guarded(self._do_fetch_case, case_number)

    def print_docket(self, case_number: str) -> bytes:
        return self._guarded(self._do_print_docket, case_number)

    def _api_documents(self, case_number):
        """The case's documents from the portal's JSON service, or None to use the page.

        None for anything unexpected: no session, an error or bot-check answer, a count that
        does not add up, or a case with hearings (their documents are read from the page).
        """
        try:
            from urllib.parse import urlparse
            from src.features._docket_api import case_key, documents_from_events, fetch_case_events, has_hearings
            row = self._rows.get(case_number)
            if row is None or not row.data_url:
                return None
            self.refresh_http()
            session = getattr(self, "_http", None)
            if session is None:
                return None
            parsed = urlparse(row.data_url)
            origin, key = f"{parsed.scheme}://{parsed.netloc}", case_key(row.data_url)
            if has_hearings(session, origin, key):
                return None
            return documents_from_events(fetch_case_events(session, origin, key), case_number, origin + "/Portal")
        except Exception:
            return None

    def iter_documents(self, case_number, on_progress=None, stop=None):
        from src.features._docket_documents import _DocumentBrowser
        documents = self._api_documents(case_number)
        if documents is not None:
            yield from documents
            return
        try:
            yield from _DocumentBrowser(self).iter_case(case_number, on_progress, stop)
        except DocketError:
            raise
        except Exception as exc:
            if _is_browser_closed(exc):
                raise BrowserUnavailableError(str(exc)) from exc
            raise PortalError(f"document_discovery:{type(exc).__name__}:{exc}") from exc

    def download_document(self, document, stop=None):
        from src.features._docket_documents import _DocumentBrowser
        return self._guarded(_DocumentBrowser(self).download, document, stop)

    def refresh_http(self) -> None:
        """Copy the browser session (cookies, user agent) into a plain HTTP session.

        Call from the thread that drives the browser; fetch_http may then run in worker threads
        with no tab and no page.
        """
        import requests
        try:
            session = requests.Session()
            for cookie in self._ctx.cookies():
                session.cookies.set(cookie["name"], cookie["value"], domain=cookie.get("domain"), path=cookie.get("path", "/"))
            session.headers["User-Agent"] = self._page.evaluate("navigator.userAgent")
            self._http = session
        except Exception:
            self._http = None  # no usable browser session: every download takes the serial path

    def fetch_http(self, url: str, filename: str):
        """One plain GET of a viewer address; a 200 that is not HTML, or it raises. Thread-safe."""
        from src.features._docket_documents import _response_filename
        from src.features._docket_files import _DocumentPayload
        session = getattr(self, "_http", None)
        if session is None:
            raise PortalError("http_session_not_ready")
        response = session.get(url, timeout=45)
        content_type = response.headers.get("content-type", "application/octet-stream")
        if response.status_code != 200:
            raise PortalError(f"direct_http_{response.status_code}")
        if "html" in content_type.lower():
            raise PortalError("direct_returned_html")
        length = response.headers.get("content-length", "")
        expected = int(length) if length.isdigit() and not response.headers.get("content-encoding") else None
        return _DocumentPayload(response.content, _response_filename(response.headers) or filename, content_type, expected)

    def _guarded(self, fn, *args):
        """Run one portal operation, translating transport failures: contract
        errors pass through, a closed browser is ``BrowserUnavailableError``,
        anything else Playwright raises is ``PortalError``."""
        if self._page is None:
            raise BrowserUnavailableError("not connected")
        try:
            return fn(*args)
        except DocketError:
            raise
        except Exception as exc:
            if _is_browser_closed(exc):
                raise BrowserUnavailableError(str(exc)) from exc
            raise PortalError(f"{type(exc).__name__}: {exc}") from exc

    # ------------------------------------------------------------------ #
    # Smart Search form
    # ------------------------------------------------------------------ #

    def _do_search(self, params: SearchParams, on_progress: ProgressCallback | None,
                   stop: StopCheck | None) -> _Collection:
        page = self._page
        self._rows = {}
        mode = SearchMode(params.mode)
        if (params.dob_from or params.dob_to) and mode not in (SearchMode.PARTY, SearchMode.CASE_NUMBER):
            raise InvalidSearchError("dob_mode")
        if mode is SearchMode.PARTY and not params.first_name.strip():
            # Owner-confirmed 2026-10-04: the portal answers "Please enter a first name."
            raise PortalError("party name search needs a first name")
        page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=30_000)
        self._handle_captcha()
        try:
            page.wait_for_selector("#caseCriteria_SearchBy", state="attached", timeout=15_000)
            page.wait_for_function(
                "() => window.jQuery && jQuery('#caseCriteria_SearchBy').data('kendoComboBox')", timeout=15_000
            )
        except self._timeout_error as exc:
            raise PortalError("search form did not load") from exc

        page.evaluate(_CLEAR_FIELDS_JS, [list(_MANAGED_TEXT_IDS), list(_MANAGED_COMBO_IDS)])
        self._open_advanced(page)
        self._set_combo(page, "[name='caseCriteria.SearchBy']", _SEARCH_BY[mode])

        if mode is SearchMode.PARTY:
            # Name fields are disabled until the search type is PartyName (run log, README).
            self._wait_enabled(page, "#caseCriteria_NameLast", 8_000)
            self._fill(page, "caseCriteria_NameLast", params.last_name.strip())
            self._fill(page, "caseCriteria_NameFirst", params.first_name.strip())
        elif mode is SearchMode.ATTORNEY:
            self._wait_enabled(page, "#caseCriteria_SearchCriteria", 15_000)
            self._fill(page, "caseCriteria_SearchCriteria", params.bar_number.strip())
        elif mode is SearchMode.CASE_NUMBER:
            self._wait_enabled(page, "#caseCriteria_SearchCriteria", 15_000)
            self._fill(page, "caseCriteria_SearchCriteria", params.case_number.strip())

        if params.start_date:
            self._fill(page, "caseCriteria.FileDateStart", params.start_date.strftime("%m/%d/%Y"))
        if params.end_date:
            self._fill(page, "caseCriteria.FileDateEnd", params.end_date.strftime("%m/%d/%Y"))
        if params.dob_from:
            self._fill(page, "caseCriteria.DOBFrom", params.dob_from.strftime("%m/%d/%Y"))
        if params.dob_to:
            self._fill(page, "caseCriteria.DOBTo", params.dob_to.strftime("%m/%d/%Y"))
        status_code = _resolve_status(params.status)
        if status_code is None:
            raise PortalError(f"unknown case status {params.status!r}")
        if status_code:
            self._set_combo(page, "#caseCriteria_CaseStatus", status_code)

        submit = page.query_selector("#btnSSSubmit")
        if not submit or not submit.is_visible():
            raise PortalError("submit button not visible")
        submit.click()

        # The portal navigates to WorkspaceMode and loads results via AJAX
        # behind a .loading spinner (scraper).
        for waiter in (
            lambda: page.wait_for_url("**/WorkspaceMode*", timeout=20_000),
            lambda: page.wait_for_selector(".loading", timeout=10_000),
            lambda: page.wait_for_selector(".loading", state="hidden", timeout=60_000),
        ):
            try:
                waiter()
            except self._timeout_error:
                pass  # already there / spinner already gone; results readiness is checked below
        self._handle_captcha()
        try:
            page.wait_for_selector("#Grid, a.caseLink, .party-card", timeout=15_000)
        except self._timeout_error:
            messages = page.evaluate(_VALIDATION_MESSAGES_JS) or []
            summary = " | ".join(str(message).strip() for message in messages if str(message).strip())
            if messages:
                _log.warning("Portal search validation summary: %s", summary)
            else:
                _log.info("Portal search returned no validation summary")
            try:
                screenshot = _search_screenshot_path()
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(screenshot), full_page=True)
                _log.info("Saved portal search diagnostic screenshot to %s", screenshot)
            except Exception:
                _log.exception("Could not save portal search diagnostic screenshot")
            if summary:
                raise PortalError("portal rejected the search: " + summary) from None
            if page.evaluate(_NO_RESULTS_JS):
                return _Collection()
            raise PortalError("search_results_timeout") from None
        collection = self._collect_all_rows(page, on_progress, stop)
        self._rows = {r.case_number: r for r in collection.rows}
        return collection

    def _wait_enabled(self, page: Any, selector: str, timeout_ms: int) -> None:
        try:
            page.wait_for_selector(f"{selector}:not([disabled])", state="visible", timeout=timeout_ms)
        except self._timeout_error as exc:
            raise PortalError(f"{selector} did not become available") from exc

    def _fill(self, page: Any, field_id: str, value: str) -> None:
        """Fill an input by id; ids with a literal dot need the attribute form (README)."""
        el = page.query_selector(f"#{field_id}") or page.query_selector(f"[id='{field_id}']")
        if el is None:
            raise PortalError(f"field {field_id} not found")
        el.fill(value)

    def _open_advanced(self, page: Any) -> None:
        """Expand #AdvOptionsMask via #AdvOptions; FileDateStart becomes visible when open."""
        date_start = page.query_selector("[id='caseCriteria.FileDateStart']")
        if date_start and date_start.is_visible():
            return
        link = page.query_selector("#AdvOptions")
        if not link or not link.is_visible():
            raise PortalError("#AdvOptions link not found")
        link.click()
        try:
            page.wait_for_selector("[id='caseCriteria.FileDateStart']", state="visible", timeout=5_000)
        except self._timeout_error as exc:
            raise PortalError("advanced panel did not expand") from exc

    def _set_combo(self, page: Any, selector: str, value: str) -> None:
        result = page.evaluate(_SET_COMBO_JS, [selector, value])
        if result not in ("set", "already"):
            raise PortalError(f"{selector}: {result}")

    # ------------------------------------------------------------------ #
    # Results collection
    # ------------------------------------------------------------------ #

    def _collect_all_rows(self, page: Any, on_progress: ProgressCallback | None = None,
                          stop: StopCheck | None = None) -> _Collection:
        def checkpoint() -> None:
            _check_stop(stop)
            self._handle_captcha()
            _check_stop(stop)

        return _ResultCollector(
            page, PORTAL_HOST, checkpoint, lambda: self._pause(stop),
            lambda count: _tick(on_progress, DOCKET_PHASE_SEARCH, count, 0),
            self._timeout_error,
        ).collect()

    # ------------------------------------------------------------------ #
    # Register of Actions (scraper: no saved source)
    # ------------------------------------------------------------------ #

    def _open_case(self, case_number: str) -> _ResultRow:
        row = self._rows.get(case_number)
        if row is None or not row.data_url:
            raise PortalError(f"{case_number} is not in the last result list")
        self._pause()
        page = self._page
        for attempt in range(2):
            try:
                page.goto(row.data_url, wait_until="domcontentloaded", timeout=30_000)
                break
            except Exception as exc:
                if attempt or _is_browser_closed(exc) or not _is_navigation_transition(exc):
                    raise
                # A portal/WAF redirect can interrupt goto before DOMContentLoaded.
                # Retry the collected case URL once; never accept an unrelated
                # page as this case just because its navigation finished.
                page.wait_for_load_state("domcontentloaded", timeout=15_000)
                self._handle_captcha()
                self._pause()
        self._handle_captcha()
        # Sections load independently via AJAX; an empty section never shows
        # these nodes, so each wait is best-effort.
        try:
            page.wait_for_selector(_ROA_LABEL_SELECTOR, timeout=15_000)
        except self._timeout_error:
            pass
        for sec in _ROA_SECTIONS:
            try:
                page.wait_for_selector(_ROA_SECTION_READY.format(sec=sec), timeout=8_000)
            except self._timeout_error:
                pass
        self._case_settled = self._wait_for_case_page()
        return row

    def _wait_for_case_page(self) -> bool:
        """Wait for the "Financial Information" heading, the last section of
        the case page, then ``_SETTLE_EXTRA_S`` more before anything reads or
        prints it. A case without that section is settled once its section
        cards are present, nothing is loading, and the page has not changed for
        ``_SETTLE_QUIET_S``. ``False`` if neither happens within
        ``_SETTLE_MAX_S``. Time spent on a human CAPTCHA is not counted."""
        page = self._page
        deadline = time.monotonic() + self._SETTLE_MAX_S
        last, quiet_since = None, None
        while True:
            started = time.monotonic()
            self._handle_captcha()
            deadline += time.monotonic() - started
            if page.evaluate(_CASE_PAGE_END_JS):
                time.sleep(self._SETTLE_EXTRA_S)
                break
            state = page.evaluate(_CASE_PAGE_SIGNATURE_JS) or {}
            now = time.monotonic()
            if not state.get("sections") or state.get("busy") or state.get("signature") != last:
                last, quiet_since = state.get("signature"), now
            elif now - quiet_since >= self._SETTLE_QUIET_S:
                break  # already quiet for longer than the extra wait
            if now >= deadline:
                return False
            time.sleep(self._SETTLE_POLL_S)
        self._handle_captcha()
        return True

    def _pause_document(self, stop: StopCheck | None = None) -> None:
        """Short delay between document downloads on an already-loaded page.

        The long ``delay_range`` protects page navigations. A document click
        on the page in hand is not a navigation: measured 2026-10-18, the
        5-10 s pause was about 69% of the ~11 s between saved filings.
        """
        low, high = min(self._delay_range[0], 1.0), min(self._delay_range[1], 2.0)
        if high > 0:
            deadline = time.monotonic() + random.uniform(low, high)
            while time.monotonic() < deadline:
                _check_stop(stop)
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))

    def _pause(self, stop: StopCheck | None = None) -> None:
        """Politeness delay between portal page navigations, with cancellation."""
        if self._pages_opened and self._delay_range[1] > 0:
            deadline = time.monotonic() + random.uniform(*self._delay_range)
            while time.monotonic() < deadline:
                _check_stop(stop)
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
        self._pages_opened += 1

    def _do_fetch_case(self, case_number: str) -> _CaseDetail:
        row = self._open_case(case_number)
        page = self._page
        lv: dict[str, str] = page.evaluate(_ROA_LABEL_VALUES_JS) or {}
        return _CaseDetail(
            case_number=row.case_number,
            style=row.style,
            case_type=lv.get("Case\xa0Type:") or lv.get("Case Type:") or row.case_type,
            status=lv.get("Case\xa0Status:") or lv.get("Case Status:") or row.status,
            filed_date=lv.get("Filed on:") or lv.get("Filed on") or row.filed_date,
            location=lv.get("Location:") or lv.get("Location") or row.location,
            judge=self._parse_judge(page),
            events=self._parse_events(page),
        )

    def _parse_judge(self, page: Any) -> str:
        m = _JUDGE_RE.search(page.evaluate(_ROA_HEARINGS_TEXT_JS) or "")
        return m.group(1).strip() if m else ""

    def _parse_events(self, page: Any) -> tuple[DocketEvent, ...]:
        """Case Events from ``.roa-event-info-event`` blocks. The portal renders
        each event twice, so blocks are de-duplicated on ``Index #``. Field
        patterns are the ones the original scraper matched in these blocks."""
        events: list[DocketEvent] = []
        seen: set[str] = set()
        for text in page.evaluate(_ROA_EVENT_TEXTS_JS) or []:
            if not text:
                continue
            index = ""
            m = _EVENT_INDEX_RE.search(text)
            if m:
                index = m.group(1)
                if index in seen:
                    continue
                seen.add(index)
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            event_date = None
            if lines and _EVENT_DATE_LINE_RE.match(lines[0]):
                event_date = _parse_portal_date(lines.pop(0))
            created = _EVENT_CREATED_RE.search(text)
            filed_by = officer = ""
            description: list[str] = []
            for line in lines:
                fm = _EVENT_FILED_BY_RE.match(line)
                om = _EVENT_OFFICER_RE.match(line)
                if fm:
                    filed_by = filed_by or fm.group(1).strip()
                elif om:
                    officer = officer or om.group(1).strip()
                elif any(p.match(line) for p in _EVENT_META_LINE_RES):
                    continue
                elif len(line) > 1 or line.isalnum():  # drop lone icon glyphs
                    description.append(line)
            events.append(
                DocketEvent(
                    index=index,
                    event_date=event_date,
                    description=" | ".join(description),
                    filing_party=filed_by,
                    judicial_officer=officer,
                    created_text=created.group(1).strip() if created else "",
                )
            )
        return tuple(events)

    # ------------------------------------------------------------------ #
    # Docket printing
    # ------------------------------------------------------------------ #

    def _do_print_docket(self, case_number: str) -> bytes:
        self._open_case(case_number)
        if not self._case_settled:
            # A half-loaded docket would be kept forever (dockets are not re-printed).
            raise PortalError("case_page_not_settled")
        page = self._page
        page.evaluate(_NEUTER_PRINT_JS)  # no native dialog can hang the browser; CDP prints
        handle = self._print_control(page)
        if handle is None:
            return self._pdf_via_cdp(page)
        popup = None
        try:
            with page.expect_popup(timeout=8_000) as pop_info:
                handle.click()
            popup = pop_info.value
            popup.evaluate(_NEUTER_PRINT_JS)
            try:
                popup.wait_for_load_state("networkidle", timeout=10_000)
            except self._timeout_error:
                pass
            return self._pdf_via_cdp(popup)
        except self._timeout_error:
            # The control navigated in place or was inert: the current page is the best capture.
            return self._pdf_via_cdp(page)
        finally:
            if popup is not None:
                try:
                    popup.close()
                except Exception:
                    pass

    def _print_control(self, page: Any) -> Any:
        visible = [el for el in page.query_selector_all(_PRINT_CONTROL_SELECTOR) if el.is_visible()]

        def label(el: Any) -> str:
            return " ".join(filter(None, (el.get_attribute("title"), el.get_attribute("aria-label"), el.inner_text()))).lower()

        preferred = [el for el in visible if "all" in label(el)]
        return (preferred or visible or [None])[0]

    @staticmethod
    def _pdf_via_cdp(page: Any) -> bytes:
        """Print the page to PDF bytes over raw CDP (works in headed Chrome)."""
        client = page.context.new_cdp_session(page)
        try:
            result = client.send(
                "Page.printToPDF",
                {
                    "printBackground": True, "preferCSSPageSize": True,
                    "paperWidth": 8.5, "paperHeight": 11,
                    "marginTop": 0.4, "marginBottom": 0.4, "marginLeft": 0.4, "marginRight": 0.4,
                },
            )
        finally:
            client.detach()
        data = result.get("data", "")
        if not data:
            raise PortalError("Page.printToPDF returned no data")
        return base64.b64decode(data)

    # ------------------------------------------------------------------ #
    # WAF / CAPTCHA
    # ------------------------------------------------------------------ #

    def _handle_captcha(self) -> None:
        """Try the reCAPTCHA checkbox, then block on the human if needed. The
        silent WAF challenge reloads on its own and is simply waited out."""
        page = self._page
        self._wait_out_silent_challenge(page)
        if not self._captcha_present(page):
            return
        if self._try_solve_captcha(page):
            return
        if self._on_captcha is None:
            raise CaptchaUnsolvedError()
        self._on_captcha()
        try:
            page.wait_for_load_state("domcontentloaded", timeout=15_000)
        except self._timeout_error:
            pass
        self._wait_out_silent_challenge(page)
        if self._captcha_present(page):
            raise CaptchaUnsolvedError()

    def _wait_out_silent_challenge(self, page: Any, wait_s: float = 20.0) -> None:
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            try:
                if page.query_selector(_SILENT_CHALLENGE_SELECTOR) is None:
                    return
            except Exception as exc:  # the challenge page reloads itself mid-query
                if _is_browser_closed(exc):
                    raise
            time.sleep(0.5)
        raise PortalError("WAF challenge did not clear")

    def _try_solve_captcha(self, page: Any, wait_s: float = 10.0) -> bool:
        """Advance the WAF challenge and click the reCAPTCHA checkbox.

        Traced with [captcha] lines while we confirm the selectors.
        """
        def say(msg: str) -> None:
            print(f"[captcha] {msg}", flush=True)

        if not self._waf_challenge_present(page):
            say("no waf container - skipping")
            return False
        say("waf container present")
        try:
            clicked = self._click_waf_begin(page)
            say(f"begin clicked={clicked}")
            try:
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass
            frame = self._recaptcha_anchor(page, wait_s=8.0)
            say(f"anchor frame={'yes' if frame else 'no'}")
            if frame is None:
                return False
            box = frame.query_selector("#recaptcha-anchor")
            say(f"checkbox={'yes' if box else 'no'}")
            if box is None:
                return False
            box.click()
            say("checkbox clicked")
        except Exception as exc:
            say(f"error {type(exc).__name__}: {exc}")
            if _is_browser_closed(exc):
                raise
            return False

        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            try:
                if not self._captcha_present(page):
                    say("cleared")
                    return True
            except Exception as exc:
                if _is_browser_closed(exc):
                    raise
            time.sleep(0.5)
        say("still a captcha after the wait - prompting")
        return False

    @staticmethod
    def _waf_challenge_present(page: Any) -> bool:
        """True only on the WAF challenge page, not a loose title match."""
        try:
            if page.query_selector("#captcha-container") is not None:
                return True
            return page.query_selector("#amzn-captcha-verify-button") is not None
        except Exception:
            return False

    @staticmethod
    def _click_waf_begin(page: Any) -> bool:
        """Press the WAF page Begin button. False when it is not that page."""
        selectors = (
            "#amzn-captcha-verify-button",
            "#captcha-container button[type='submit']",
            "button:has-text('Begin')",
        )
        for selector in selectors:
            try:
                el = page.query_selector(selector)
            except Exception:
                continue
            if el is not None and el.is_visible():
                el.click()
                return True
        return False

    @staticmethod
    def _recaptcha_anchor(page: Any, wait_s: float = 5.0) -> Any:
        """The reCAPTCHA anchor frame once it renders, or None."""
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            try:
                frames = page.frames
            except Exception:
                frames = []
            for frame in frames:
                if "recaptcha/api2/anchor" in (frame.url or ""):
                    return frame
            time.sleep(0.3)
        return None


    @staticmethod
    def _captcha_present(page: Any) -> bool:
        for attempt in range(3):
            try:
                title = (page.title() or "").lower()
                if any(word in title for word in _CAPTCHA_TITLE_WORDS):
                    return True
                for selector in _CAPTCHA_SELECTORS:
                    el = page.query_selector(selector)
                    if el is not None and el.is_visible():
                        return True
                return False
            except Exception as exc:
                if attempt == 2 or _is_browser_closed(exc) or not _is_navigation_transition(exc):
                    raise
                # Reloading destroys the old JS context. Inspect the newly
                # loaded page again, including its human CAPTCHA controls.
                page.wait_for_load_state("domcontentloaded", timeout=15_000)
