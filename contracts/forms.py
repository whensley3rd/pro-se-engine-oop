"""Contract: court-form and local-rule downloads from nccourts.gov.

The NC Courts site publishes two listings with the same structure: the
statewide AOC forms and the per-county local rules and forms. A download
walks the chosen listing, follows every item to its detail page, and saves
the PDF it finds there into ``dest_folder``. The result is a folder of
reference PDFs for the case, not evidence: nothing here enters intake or the
inventory, and nothing is classified.

Binding behaviour every implementation must honour:

* **Nothing is overwritten.** A file already in ``dest_folder`` with the
  name a document would be saved under is counted as ``skipped`` and left
  byte-for-byte alone. Re-running a download is therefore safe and only
  fetches what is missing.
* **Per-document failures do not abort the run.** A detail page without a
  PDF, or a PDF that fails to download, is recorded in ``failed`` and the
  rest proceed. Only an unreachable or unparseable listing fails the run.
* **Counties are named, never numbered.** The site's internal taxonomy ids
  are an implementation detail; callers pass one of ``NC_COUNTIES``.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from contracts.auth import Session
from contracts.errors import AppError
from contracts.progress import ProgressCallback, StopCheck

#: Progress ``phase`` identifiers emitted by ``FormsDownloader.download``.
#: ``LISTING`` ticks once per listing page (``total`` unknown); ``DOCUMENT``
#: ticks once per item with ``total`` set to the number of items listed.
FORMS_PHASE_LISTING = "listing"
FORMS_PHASE_DOCUMENT = "document"

#: The 100 North Carolina counties, as the site names them. The only values
#: ``county`` accepts.
NC_COUNTIES: tuple[str, ...] = (
    "Alamance", "Alexander", "Alleghany", "Anson", "Ashe", "Avery", "Beaufort", "Bertie",
    "Bladen", "Brunswick", "Buncombe", "Burke", "Cabarrus", "Caldwell", "Camden", "Carteret",
    "Caswell", "Catawba", "Chatham", "Cherokee", "Chowan", "Clay", "Cleveland", "Columbus",
    "Craven", "Cumberland", "Currituck", "Dare", "Davidson", "Davie", "Duplin", "Durham",
    "Edgecombe", "Forsyth", "Franklin", "Gaston", "Gates", "Graham", "Granville", "Greene",
    "Guilford", "Halifax", "Harnett", "Haywood", "Henderson", "Hertford", "Hoke", "Hyde",
    "Iredell", "Jackson", "Johnston", "Jones", "Lee", "Lenoir", "Lincoln", "Macon",
    "Madison", "Martin", "McDowell", "Mecklenburg", "Mitchell", "Montgomery", "Moore", "Nash",
    "New Hanover", "Northampton", "Onslow", "Orange", "Pamlico", "Pasquotank", "Pender", "Perquimans",
    "Person", "Pitt", "Polk", "Randolph", "Richmond", "Robeson", "Rockingham", "Rowan",
    "Rutherford", "Sampson", "Scotland", "Stanly", "Stokes", "Surry", "Swain", "Transylvania",
    "Tyrrell", "Union", "Vance", "Wake", "Warren", "Washington", "Watauga", "Wayne",
    "Wilkes", "Wilson", "Yadkin", "Yancey",
)


class FormsListing(str, Enum):
    """Which nccourts.gov listing to walk."""

    AOC_FORMS = "aoc_forms"
    LOCAL_RULES = "local_rules"


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FormsDownloadReport:
    """Outcome of one ``download``.

    ``listed`` is how many items the listing offered; every one of them is
    counted in exactly one of ``downloaded``, ``skipped`` or ``failed``.
    ``failed`` holds the titles of the items that produced no file, as the
    listing showed them. ``county`` is empty for ``AOC_FORMS``.
    """

    case_id: int
    listing: FormsListing
    county: str
    dest_folder: str
    started_at: datetime
    finished_at: datetime
    listed: int
    downloaded: int
    skipped: int
    failed: tuple[str, ...]


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class FormsError(AppError):
    """Base class for form-download failures."""


class UnknownCountyError(FormsError):
    """``county`` is not one of ``NC_COUNTIES``. ``county`` holds the text."""

    def __init__(self, county: str) -> None:
        super().__init__(county)
        self.county = county


class FormsSiteError(FormsError):
    """The listing could not be fetched or could not be parsed. Nothing
    downloaded in this run is undone, but the run did not finish."""


class FormsAbortedError(FormsError):
    """``stop()`` returned ``True``. Files already saved stay saved."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class FormsDownloader(ABC):
    """Downloads AOC forms and county local rules into a case folder."""

    @abstractmethod
    def download(
        self,
        session: Session,
        case_id: int,
        listing: FormsListing,
        dest_folder: str,
        county: str = "",
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> FormsDownloadReport:
        """Walk ``listing`` and save every PDF it links to under ``dest_folder``.

        ``county`` must be empty or one of ``NC_COUNTIES`` whatever the
        listing (the check is exact, including case). It narrows
        ``LOCAL_RULES`` to one county; ``AOC_FORMS`` accepts a valid county
        and ignores it, reporting ``county == ""``. Files are
        named from the document title with a ``.pdf`` suffix; a name already
        present in ``dest_folder`` is skipped, never overwritten. Progress
        phases: ``FORMS_PHASE_LISTING``, ``FORMS_PHASE_DOCUMENT``.

        Raises:
            UnknownCountyError: ``county`` is not a known county; nothing fetched.
            RootNotFoundError: ``dest_folder`` is not an existing directory.
            FormsSiteError: The listing could not be fetched or parsed.
            FormsAbortedError: ``stop()`` returned ``True``.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A PDF could not be written.
        """
