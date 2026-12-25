"""Contract: the Excel master ledger of one case.

The workbook is the main record (owner decision, 2026-10-20). The database copy
of case facts is a cache that ``sync`` can rebuild from the workbook.

The working copy is made once, byte for byte, from ``original_ledger_path``.
The original is never opened for writing. Only the catalog sheets named by
``CATALOG_SHEETS`` are ever written; every other sheet is protected.

``sync`` compares each catalog row with its value at the previous sync:

* changed only in the workbook: the database takes the workbook value;
* changed only in the database: the workbook takes the database value;
* changed in both: the workbook wins and a ``CONFLICT`` issue is reported;
* only in the workbook: imported (this is the rebuild);
* only in the database: appended to the sheet; if it had been synced before,
  someone deleted it in Excel, so a ``RESTORED`` issue is reported.

``Intake_Batches``, ``Runs``, ``Rules`` and ``Decision_Log`` are the
application's own records (rules are edited in their YAML files): an edited row is restored from the database. They are still read
from the workbook when the database has lost them.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

from contracts.auth import Session
from contracts.errors import AppError

LEDGER_FILENAME = "0__Chronological_Ledger.xlsx"

CATALOG_SHEETS: tuple[str, ...] = (
    "Settings",
    "Intake_Batches",
    "File_Inventory",
    "Runs",
    "Vocabulary",
    "Rules",
    "Doc_Proposals",
    "Doc_Inventory",
    "Excerpt_Map",
    "Decision_Log",
)


class LedgerIssueCode(str, Enum):
    CONFLICT = "conflict"  # changed on both sides; the workbook value was kept
    RESTORED = "restored"  # deleted or edited where that is not allowed; written back
    INVALID = "invalid"  # a workbook value the application cannot accept; left untouched


@dataclass(frozen=True)
class LedgerIssue:
    sheet: str
    record_id: str
    code: LedgerIssueCode


@dataclass(frozen=True)
class LedgerReport:
    """``written`` rows went to the workbook, ``read_back`` rows came from it.
    ``created`` is true when this call made the working copy."""

    path: str
    created: bool
    written: int
    read_back: int
    issues: tuple[LedgerIssue, ...]


@dataclass(frozen=True)
class LedgerStatus:
    """``pending`` rows differ between the workbook and the database."""

    path: str
    exists: bool
    pending: int


class LedgerError(AppError):
    """Base class for master-ledger failures."""


class LedgerNotConfiguredError(LedgerError):
    """``working_ledger_path`` is empty, or there is no working copy yet and
    ``original_ledger_path`` is empty."""


class LedgerTemplateError(LedgerError):
    """The original is missing or unreadable, or holds content (drawings,
    charts, pivot tables, macros, sheet extensions) that saving would drop."""


class LedgerLockedError(LedgerError):
    """The working copy is open in Excel or changed during the save. Nothing
    was written; closing it and syncing again is safe."""


class LedgerSheetError(LedgerError):
    """The working copy is unreadable, belongs to another case, or a catalog
    sheet's header row was changed."""


class CaseLedger(ABC):
    @abstractmethod
    def sync(self, session: Session, case_id: int) -> LedgerReport:
        """Create the working copy if needed and reconcile it with the database.
        ``working_ledger_path`` is the workbook (``*.xlsx``) or the folder that
        receives ``LEDGER_FILENAME``. Idempotent: an unchanged case writes
        nothing and leaves the file untouched.

        Raises:
            LedgerNotConfiguredError, LedgerTemplateError, LedgerLockedError,
            LedgerSheetError, CaseNotFoundError, SessionExpiredError,
            StorageError.
        """

    @abstractmethod
    def status(self, session: Session, case_id: int) -> LedgerStatus:
        """What ``sync`` would have to reconcile. Writes nothing.

        Raises:
            LedgerNotConfiguredError, LedgerSheetError, CaseNotFoundError,
            SessionExpiredError, StorageError.
        """
