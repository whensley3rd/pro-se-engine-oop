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
from dataclasses import dataclass, field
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
DOCKET_PHASE_DOCUMENT = "document"


class SearchMode(str, Enum):
    ATTORNEY = "attorney"
    CASE_NUMBER = "case_number"
    PARTY = "party"
    DATE_RANGE = "date_range"


class PartyRole(str, Enum):
    """Saved tracking label, not a portal search filter or portal type code."""

    NONE = ""
    PLAINTIFF = "plaintiff"
    DEFENDANT = "defendant"
    ATTORNEY = "attorney"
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
    refuses a party search without a first name); ``DATE_RANGE`` needs at
    least one filing-date bound. ``start_date`` and ``end_date`` are optional
    filing-date filters for the other modes, with either bound allowed alone.

    ``dob_from`` and ``dob_to`` are optional Date of Birth bounds for PARTY
    and CASE_NUMBER searches, matching the portal's DOBFrom and DOBTo fields.
    Use the same date in both fields for an exact birth date. Birth-date
    filters are not supported with ATTORNEY or DATE_RANGE searches. For either
    date range, a supplied lower bound must not follow a supplied upper bound.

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
    dob_from: date | None = None
    dob_to: date | None = None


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


class FilingDownloadStatus(str, Enum):
    SAVED = "saved"
    PRESENT = "already_present"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


@dataclass(frozen=True)
class FilingDocumentResult:
    case_number: str
    document_id: str
    original_filename: str
    status: FilingDownloadStatus
    saved_path: str = ""
    size: int = 0
    sha256: str = ""
    error: str = ""


@dataclass(frozen=True)
class FilingDiscoveryIssue:
    case_number: str
    reason: str
    scope: str = ""
    page: int = 1
    diagnostics: PaginationDiagnostics | None = None


@dataclass(frozen=True)
class FilingDownloadReport:
    """Distinct documents, not links or party listings. complete covers discovery
    and accessible downloads; unavailable files remain explicitly counted.
    The default is unattempted/incomplete for older DocketPrintResult callers.
    """

    discovered: int = 0
    saved: int = 0
    already_present: int = 0
    unavailable: int = 0
    failed: int = 0
    complete: bool = False
    documents: tuple[FilingDocumentResult, ...] = ()
    issues: tuple[FilingDiscoveryIssue, ...] = ()


@dataclass(frozen=True)
class PaginationDiagnostics:
    listing_kind: str
    expected: int
    actual: int
    total: int
    page_size: int
    unique_cases: int
    widget_total: int | None = None
    pager_total: int | None = None
    page_index: int | None = None


@dataclass(frozen=True)
class DocketPrintFailure:
    """One case whose docket PDF was not saved, and why (the exception's reason)."""

    case_number: str
    reason: str


@dataclass(frozen=True)
class DocketPrintResult:
    """Docket counts stay in saved/failed; original filings have their own report.
    Existing positional construction remains supported.
    """

    search_id: int
    dest_folder: str
    saved: int
    failed: int
    finished_at: datetime
    filings: FilingDownloadReport = field(default_factory=FilingDownloadReport)
    already_present: int = 0
    failures: tuple[DocketPrintFailure, ...] = ()
    cases_found: int = 0  # cases the search returned, whether or not their dockets saved


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class DocketError(AppError):
    """Base class for docket-search failures."""


class InvalidSearchError(DocketError):
    """A search field is missing or invalid.

    ``field`` identifies the problem for UI translation: label, mode,
    bar_number, case_number, last_name, first_name, filing_dates,
    filing_date_order, dob_order, dob_mode, or status.
    """

    def __init__(self, field: str = "") -> None:
        self.field = field
        super().__init__(field)


class SearchNotFoundError(DocketError):
    """No saved search has that id in this case."""


class RunNotFoundError(DocketError):
    """No run has that id in this case."""


class BrowserUnavailableError(DocketError):
    """The debug browser could not be reached or launched."""


class PortalError(DocketError):
    """The portal returned something the implementation could not parse,
    or a request failed."""


class IncompleteCollectionError(PortalError):
    """Pagination did not finish. Discovered cases were processed before raising.

    ``scope`` identifies the results owner; ``page`` is the requested page;
    ``reason`` is a diagnostic code. ``run`` is the finalized FAILED run, or
    ``print_result`` summarizes PDFs saved/failed from the discovered subset.
    Neither a failed collection nor cancellation advances the successful-run
    timestamp or establishes a complete baseline. Cancellation takes priority
    and does not continue processing the discovered subset.
    """

    def __init__(
        self, scope: str, page: int, reason: str, *,
        run: SearchRun | None = None,
        print_result: DocketPrintResult | None = None,
        diagnostics: PaginationDiagnostics | None = None,
    ) -> None:
        self.scope = scope
        self.page = page
        self.reason = reason
        self.run = run
        self.print_result = print_result
        self.diagnostics = diagnostics
        detail = ""
        if diagnostics:
            detail = (f":kind={diagnostics.listing_kind}:expected={diagnostics.expected}"
                      f":actual={diagnostics.actual}:total={diagnostics.total}"
                      f":size={diagnostics.page_size}:unique_cases={diagnostics.unique_cases}"
                      f":widget_total={diagnostics.widget_total}:pager_total={diagnostics.pager_total}")
        super().__init__(f"incomplete_collection:{scope}:page={page}:{reason}{detail}")


class CaptchaUnsolvedError(DocketError):
    """A CAPTCHA appeared and no ``on_captcha`` hook was supplied, or it was
    still unsolved when the hook returned."""


class SearchAbortedError(DocketError):
    """``stop()`` returned ``True``. The run is recorded as ``ABORTED``."""

    def __init__(self, *, print_result: DocketPrintResult | None = None) -> None:
        self.print_result = print_result
        super().__init__("search_aborted")


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class DocketSearcher(ABC):
    """Saves portal searches, runs them, and reports what changed."""

    @abstractmethod
    def open_debug_browser(self, session: Session) -> None:
        """Ensure the configured debug Chrome is available for portal work.

        Reuse an answering endpoint; otherwise launch local Chrome with a
        dedicated profile and the portal page. No case or saved search is
        required, and no search is run.

        Raises:
            BrowserUnavailableError: Chrome cannot be found, launched or
                reached, or an unavailable endpoint is not local.
            SessionExpiredError: ``session`` is not valid.
        """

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
                mode, date bounds reversed, birth dates used with an
                unsupported mode, or ``status`` not on the portal's list.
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
        """Replace a saved search's label, criteria and tracking fields.

        ``id``, ``created_at``, ``last_run_at``, its runs, cases and changes
        are kept; the next run compares against the cases already recorded.
        Validation is the same as ``save_search``; on error nothing changes.

        Raises:
            InvalidSearchError: As for ``save_search``.
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be written.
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
            IncompleteCollectionError: Pagination failed. Discovered cases
                have been stored; ``run`` contains the finalized FAILED run.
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
        """Save dockets AND all accessible original filings for every matching case.
        Attorney searches use their saved bar number; case numbers are collected
        automatically. Original documents and attachments are saved beneath each
        case folder (layout below), with a durable identity/size/hash manifest.
        The manifest is created when discovery starts, including zero-document
        cases. Its discovery status and issues persist on failure/cancellation;
        advertised documents without usable controls/identity are incomplete,
        never an unqualified zero-document success.
        Verified documents are reused, missing/corrupt ones retried without
        overwriting user files. Discovery always runs even if a docket exists.
        Partial results stay on disk; filing counts/issues qualify completeness.
        No original document is substituted with a printed viewer/docket.

        Save the Register of Actions of every case of the search as a PDF
        under ``dest_folder``. Layout::

            <dest_folder>/Case File Index.csv
            <dest_folder>/Case No. <case number, path-safe>/
                Docket/<YYYY-MM-DD> Case No. <case> Docket.pdf
                Case Events/<event date> Case No. <case> <event name>.<ext>
                Hearings/Notices & Orders/<event date> Case No. <case> <event name>.<ext>
                .prose-case-files.json

        The layout matches the original engine's case tree. ``<event name>``
        is the event type, then `` - <description>`` when the row has one
        (the description alone when it already starts with the type). A
        document whose event row cannot be read keeps the portal's own file
        name. ``" v02"``, ``" v03"``... are appended on a name collision.

        ``Case File Index.csv`` (UTF-8 with BOM, header written once) gets
        one appended row per docket or document saved, and per document
        moved to a new name, with the original engine's columns:
        CaseNumber, County, Caption, Category, EventDate, EventIndex,
        Description, CreatedDateTime, JudicialOfficer, FilingParty,
        DownloadedDateTime, SourceUrl, LocalPath, SHA256. A row that cannot
        be written (e.g. the file is open in Excel) is a filing discovery
        issue; a document's row is retried on the next run.

        A case whose ``Docket`` folder already holds any docket PDF is
        skipped for printing and counted in ``already_present``; filings
        are still discovered and downloaded. Nothing
        is ever overwritten. Deleting the PDF forces a re-print. (Printed
        PDFs carry creation timestamps, so byte comparison cannot tell an
        unchanged docket from a changed one.) Progress phase:
        ``DOCKET_PHASE_DOWNLOAD``.

        Raises:
            RootNotFoundError: ``dest_folder`` is not an existing directory.
            BrowserUnavailableError, PortalError, CaptchaUnsolvedError,
            SearchAbortedError: As for ``run``.
            IncompleteCollectionError: Pagination failed. Discovered PDFs
                and original filings have been processed; ``print_result``
                contains separate docket/filing counts and discovery issues.
            SearchAbortedError: Completed files and manifest entries remain;
                ``print_result`` retains partial docket/filing counts.
            SearchNotFoundError: No such search.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A PDF could not be written.
        """
