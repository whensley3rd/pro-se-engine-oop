"""Contract: eCourts docket search with change detection.

Replaces the legacy Playwright scraper's public surface. A *saved search*
describes what to look for on the portal (by attorney bar number, case
number, party name or filing date range). A *run* executes it: every case in
the result list is fetched, its Register of Actions parsed, and the result
diffed against what the previous run stored. The first run for a search is
the baseline and reports no changes.

The portal is slow and human-gated (CAPTCHA is never automated), so ``run``
takes the standard progress and stop callbacks plus an ``on_captcha`` hook
that blocks until the human has solved it in the browser.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Callable

from contracts.auth import Session
from contracts.errors import AppError
from contracts.progress import ProgressCallback, StopCheck

#: Invoked when the portal shows a CAPTCHA. Returns once the human has solved it.
CaptchaCallback = Callable[[], None]

#: Progress ``phase`` identifiers emitted by ``DocketSearcher.run``.
DOCKET_PHASE_SEARCH = "search"
DOCKET_PHASE_CASE = "case"
DOCKET_PHASE_DOWNLOAD = "download"


class SearchMode(str, Enum):
    ATTORNEY = "attorney"
    CASE_NUMBER = "case_number"
    PARTY = "party"
    DATE_RANGE = "date_range"


class PartyRole(str, Enum):
    """Role of a tracked party relative to the user's own case."""

    NONE = ""
    OPPOSING_COUNSEL = "OC"
    OPPOSING_PARTY = "OP"
    WITNESS = "W"


class SearchRunStatus(str, Enum):
    RUNNING = "running"
    COMPLETE = "complete"
    ABORTED = "aborted"
    FAILED = "failed"


class ChangeType(str, Enum):
    NEW_CASE = "new_case"
    STYLE = "style"
    CASE_TYPE = "case_type"
    STATUS = "status"
    FILED_DATE = "filed_date"
    LOCATION = "location"
    JUDGE = "judge"
    EVENTS = "events"


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SearchParams:
    """What to search for. Which fields matter depends on ``mode``:
    ``ATTORNEY`` needs ``bar_number``; ``CASE_NUMBER`` needs ``case_number``;
    ``PARTY`` needs both ``last_name`` and ``first_name`` (the portal
    refuses a party search without a first name); ``DATE_RANGE`` needs
    ``start_date`` and ``end_date``.

    ``status`` optionally narrows any mode to the portal's Case Status
    filter. Empty means no filter. Otherwise it is a label or a code from
    the portal's own Case Status list (``"Pending"`` or ``"PEND"``),
    matched case-insensitively; a value not on that list is rejected by
    ``save_search``. The list is portal data the implementation carries,
    not part of this contract."""

    mode: SearchMode
    bar_number: str = ""
    case_number: str = ""
    first_name: str = ""
    last_name: str = ""
    start_date: date | None = None
    end_date: date | None = None
    status: str = ""


@dataclass(frozen=True)
class SavedSearch:
    id: int
    case_id: int
    label: str
    params: SearchParams
    tracked_party: str
    tracked_party_role: PartyRole
    created_at: datetime
    last_run_at: datetime | None


@dataclass(frozen=True)
class DocketEvent:
    """One Register-of-Actions row as the portal shows it. ``created_text``
    is the portal's own created-date string, kept verbatim."""

    index: str
    event_date: date | None
    description: str
    filing_party: str
    judicial_officer: str
    created_text: str


@dataclass(frozen=True)
class CaseRecord:
    """One case as last seen for a search."""

    id: int
    search_id: int
    case_number: str
    style: str
    case_type: str
    status: str
    filed_date: date | None
    location: str
    judge: str
    events: tuple[DocketEvent, ...]
    first_seen_at: datetime
    last_seen_at: datetime


@dataclass(frozen=True)
class ChangeRecord:
    """One detected difference between two runs.

    ``old_value`` and ``new_value`` are raw, never display text. For a
    field change (``STYLE``, ``CASE_TYPE``, ``STATUS``, ``FILED_DATE``,
    ``LOCATION``, ``JUDGE``) they are the portal's values as stored on
    ``CaseRecord``, dates as ISO ``YYYY-MM-DD``. For ``EVENTS`` they are
    JSON arrays of event objects with the ``DocketEvent`` field names as
    keys (``index``, ``event_date`` as ISO or empty, ``description``,
    ``filing_party``, ``judicial_officer``, ``created_text``). For
    ``NEW_CASE`` ``old_value`` is empty.
    """

    id: int
    run_id: int
    case_number: str
    change_type: ChangeType
    old_value: str
    new_value: str
    detected_at: datetime


@dataclass(frozen=True)
class SearchRun:
    """``error`` is the recorded failure text of a ``FAILED`` run, empty otherwise."""

    id: int
    search_id: int
    started_at: datetime
    finished_at: datetime | None
    status: SearchRunStatus
    cases_seen: int
    changes_found: int
    error: str = ""


@dataclass(frozen=True)
class DocketPrintResult:
    """Outcome of saving docket PDFs for every case of a search."""

    search_id: int
    dest_folder: str
    saved: int
    failed: int
    finished_at: datetime


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class DocketError(AppError):
    """Base class for docket-search failures."""


class InvalidSearchError(DocketError):
    """``params`` lacks the field(s) its ``mode`` requires (for ``PARTY``,
    either name), a ``DATE_RANGE`` starts after it ends, ``status`` is not
    on the portal's Case Status list, or ``label`` is empty."""


class SearchNotFoundError(DocketError):
    """No saved search has that id in this case."""


class RunNotFoundError(DocketError):
    """No run has that id in this case."""


class BrowserUnavailableError(DocketError):
    """The debug browser could not be reached or launched."""


class PortalError(DocketError):
    """The portal returned something the implementation could not parse,
    or a request failed."""


class CaptchaUnsolvedError(DocketError):
    """A CAPTCHA appeared and no ``on_captcha`` hook was supplied, or it was
    still unsolved when the hook returned."""


class SearchAbortedError(DocketError):
    """``stop()`` returned ``True``. The run is recorded as ``ABORTED``."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class DocketSearcher(ABC):
    """Saves portal searches, runs them, and reports what changed."""

    @abstractmethod
    def save_search(
        self,
        session: Session,
        case_id: int,
        label: str,
        params: SearchParams,
        tracked_party: str = "",
        tracked_party_role: PartyRole = PartyRole.NONE,
    ) -> SavedSearch:
        """Store a search for later runs.

        Raises:
            InvalidSearchError: ``label`` empty, ``params`` incomplete for its
                mode, or ``status`` not on the portal's Case Status list.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The search could not be persisted.
        """

    @abstractmethod
    def searches(self, session: Session, case_id: int) -> list[SavedSearch]:
        """Every saved search for the case, in creation order.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def delete_search(self, session: Session, case_id: int, search_id: int) -> None:
        """Remove a saved search and its runs, cases and changes.

        Raises:
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be written.
        """

    @abstractmethod
    def run(
        self,
        session: Session,
        case_id: int,
        search_id: int,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
        on_captcha: CaptchaCallback | None = None,
    ) -> SearchRun:
        """Execute the search, store every case seen, and diff against the
        previous run. The first run is the baseline: ``changes_found == 0``.
        Cases are written as they are fetched, so an aborted run keeps what
        it got. Progress phases: ``DOCKET_PHASE_SEARCH``, ``DOCKET_PHASE_CASE``.

        Raises:
            BrowserUnavailableError: No browser; no run is recorded.
            PortalError: The portal failed; the run is recorded ``FAILED``.
            CaptchaUnsolvedError: See the class docstring; run recorded ``FAILED``.
            SearchAbortedError: ``stop()`` returned ``True``; run recorded ``ABORTED``.
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: Results could not be persisted.
        """

    @abstractmethod
    def cases(self, session: Session, case_id: int, search_id: int) -> list[CaseRecord]:
        """Every case last seen for the search, sorted by case number.

        Raises:
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def runs(self, session: Session, case_id: int, search_id: int) -> list[SearchRun]:
        """Every run of the search, newest first.

        Raises:
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def changes(self, session: Session, case_id: int, run_id: int) -> list[ChangeRecord]:
        """Every change detected by one run, in detection order.

        Raises:
            RunNotFoundError: No such run.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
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
        """Save the Register of Actions of every case of the search as a PDF
        under ``dest_folder``. Layout::

            <dest_folder>/Cases/CaseNo<case number, path-safe>/
                <YYYY-MM-DD>-Docket-CaseNo<case number>.pdf

        with ``" v02"``, ``" v03"``... appended on a same-day name
        collision. A case whose folder already holds any docket PDF is
        skipped and counted in neither ``saved`` nor ``failed``; nothing
        is ever overwritten. Deleting the PDF forces a re-print. (Printed
        PDFs carry creation timestamps, so byte comparison cannot tell an
        unchanged docket from a changed one.) Progress phase:
        ``DOCKET_PHASE_DOWNLOAD``.

        Raises:
            RootNotFoundError: ``dest_folder`` is not an existing directory.
            BrowserUnavailableError, PortalError, CaptchaUnsolvedError,
            SearchAbortedError: As for ``run``.
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A PDF could not be written.
        """
