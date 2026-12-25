"""Contract: logged, reversible changes to reviewed inventory rows.

Every change appends one ``Decision_Log`` entry per column, holding
``column=old`` and ``column=new``, so a range of the log can be undone.
Nothing is deleted: a document is taken out of use with status
``withdrawn``. Nothing is written unless ``commit`` is true; the default is a
preview of exactly what would change.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from contracts.auth import Session
from contracts.errors import AppError
from contracts.vocab import PrivilegeClass

DOC_STATUSES: tuple[str, ...] = ("active", "withdrawn")


@dataclass(frozen=True)
class DocSelection:
    """Which rows to change. Given criteria must all hold; at least one is
    required, so a blank selection never means every row."""

    doc_ids: tuple[str, ...] = ()
    doc_type: str = ""
    custodian: str = ""
    issue_tag: str = ""


@dataclass(frozen=True)
class DocChange:
    """New values; ``None`` leaves a column alone."""

    doc_type: str | None = None
    custodian: str | None = None
    issue_tags: tuple[str, ...] | None = None
    privilege_class: PrivilegeClass | None = None
    status: str | None = None


@dataclass(frozen=True)
class ColumnChange:
    """``old`` and ``new`` are the stored text of the column."""

    doc_id: str
    column: str
    old: str
    new: str


@dataclass(frozen=True)
class RecatalogResult:
    """The log ids are empty unless ``committed`` and something changed."""

    changes: tuple[ColumnChange, ...]
    committed: bool
    first_log_id: str = ""
    last_log_id: str = ""


class RecatalogError(AppError):
    """Base class for recatalog failures."""


class EmptyRecatalogError(RecatalogError):
    """No selection criterion, no new value, or a blank reason."""


class UndoConflictError(RecatalogError):
    """The range holds no change that can be undone, or a later change altered
    a value the range set. Nothing was written."""


class InventoryEditor(ABC):
    @abstractmethod
    def recatalog(
        self,
        session: Session,
        case_id: int,
        selection: DocSelection,
        change: DocChange,
        reviewer: str,
        reason: str,
        commit: bool = False,
    ) -> RecatalogResult:
        """Change the selected rows. All rows change together or none do.
        A new ``doc_type`` also sets its ``document_family``.

        Raises:
            EmptyRecatalogError: Nothing selected, nothing to set, or no reason.
            VocabularyError: A new value is not allowed.
            CaseNotFoundError, SessionExpiredError, StorageError.
        """

    @abstractmethod
    def undo(
        self,
        session: Session,
        case_id: int,
        first_log_id: str,
        last_log_id: str,
        reviewer: str,
        reason: str,
        commit: bool = False,
    ) -> RecatalogResult:
        """Put back the values that the log entries in the inclusive range
        replaced. The undo is logged like any other change.

        Raises:
            EmptyRecatalogError: No reason.
            UndoConflictError: Nothing to undo, or a value changed since.
            CaseNotFoundError, SessionExpiredError, StorageError.
        """
