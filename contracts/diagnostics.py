"""Contract: setup and diagnostics checks ("is this computer ready?").

The first-run wizard and the Settings screen both ask the same question:
is Chrome installed, is the debug browser up, are the OCR tools present,
can we write the documents folder, does the saved-data file open. The
legacy module answered with ready-made sentences; this contract answers
with machine data (a check id, a status, where the thing was found, the
raw error text) and leaves the wording to the UI.

Two things make this contract unusual among its siblings:

* **No session.** The checks exist to diagnose a machine where nothing
  else works yet, including login. ``canonical_case_number`` is the
  precedent for a sessionless method.
* **``run_checks`` never raises.** A database that will not open is a
  ``CheckResult`` with ``status == ERROR``, not a ``StorageError``. The one
  exception is a programming error in the implementation, which is a bug.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

#: Where the docket search expects Chrome's remote-debugging endpoint unless
#: the user configured another.
DEFAULT_DEBUG_BROWSER_URL = "http://127.0.0.1:9222"

#: ``log_tail`` lines ``diagnostics`` returns when the caller does not say.
DEFAULT_LOG_TAIL_LINES = 200


class CheckId(str, Enum):
    """Every requirement the checker knows about, in report order."""

    CHROME = "chrome"  # chrome.exe on disk; the docket search drives it
    DEBUG_BROWSER = "debug_browser"  # a browser answering at the debug URL
    TESSERACT = "tesseract"  # OCR engine for scanned PDFs
    GHOSTSCRIPT = "ghostscript"  # PDF repair before OCR
    DOCUMENTS_FOLDER = "documents_folder"  # the user's documents folder is writable
    DATABASE = "database"  # the saved-data file opens


#: Checks the app can run without. Everything else is required.
OPTIONAL_CHECKS: frozenset[CheckId] = frozenset({CheckId.DEBUG_BROWSER, CheckId.TESSERACT, CheckId.GHOSTSCRIPT})


class CheckStatus(str, Enum):
    OK = "ok"
    NOT_CONFIGURED = "not_configured"  # nothing to check yet (no folder chosen)
    MISSING = "missing"  # tool or file not found
    UNREACHABLE = "unreachable"  # nothing answers at the URL
    ERROR = "error"  # found but failed; ``error`` holds the raw text


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CheckResult:
    """One requirement, checked.

    ``location`` is the path or URL that was probed or found (empty when
    there is nothing to point at). ``error`` is the operating system's or
    library's own message when ``status`` is ``ERROR``, verbatim, else
    empty. Neither is composed for display.
    """

    check: CheckId
    status: CheckStatus
    required: bool
    location: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status is CheckStatus.OK


@dataclass(frozen=True)
class SetupReport:
    """One ``CheckResult`` per ``CheckId``, in ``CheckId`` order."""

    checked_at: datetime
    results: tuple[CheckResult, ...]

    @property
    def ready(self) -> bool:
        """``True`` when every required check is ``OK``."""
        return all(r.ok for r in self.results if r.required)


@dataclass(frozen=True)
class Diagnostics:
    """The end of the debug log plus the facts a support reader needs.

    ``log_tail`` is the last ``max_lines`` lines of the log verbatim, or
    empty when there is no log yet. ``frozen_build`` says whether this is
    the packaged executable rather than a source checkout. ``log_error`` is
    the raw text of a failure to read the log, else empty.
    """

    generated_at: datetime
    app_version: str
    frozen_build: bool
    log_path: str
    log_tail: tuple[str, ...]
    log_error: str = ""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class SetupChecker(ABC):
    """Probes the machine and reports what is ready and what is not."""

    @abstractmethod
    def run_checks(
        self,
        documents_folder: str = "",
        debug_browser_url: str = DEFAULT_DEBUG_BROWSER_URL,
    ) -> SetupReport:
        """Probe every ``CheckId`` and report. Never raises.

        ``DOCUMENTS_FOLDER`` is ``NOT_CONFIGURED`` when ``documents_folder``
        is empty, ``OK`` when the folder exists (or could be created) and a
        file can be written in it, else ``ERROR``. ``DEBUG_BROWSER`` is
        ``OK`` when something answers at ``debug_browser_url``, else
        ``UNREACHABLE``. Tools are ``OK`` with their path as ``location`` or
        ``MISSING``. ``DATABASE`` is ``OK`` with the file's path or ``ERROR``.
        """

    @abstractmethod
    def diagnostics(self, max_lines: int = DEFAULT_LOG_TAIL_LINES) -> Diagnostics:
        """The last ``max_lines`` lines of the debug log and the environment
        facts. Never raises; an unreadable log is reported in ``log_error``.
        """
