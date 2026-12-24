"""Contract: document classes, their folder tree, and class assignment.

A *document class* is one row of the human-authored filing table
(``data/classes.csv``: ``class_id``, ``relative_path``, ``scope``). It says
where a record is filed. It is independent of ``doc_type``, which says what a
record is, and neither is derived from the other.

* Each inventory document has at most one primary class at a time, chosen by
  a named person with a reason. Nothing here classifies automatically, and
  nothing is derived from a filename or folder path.
* Changes are appended to the class history. Nothing is overwritten.
* The folder tree is output: empty folders for a staging area. Creating it
  never moves, copies, renames or deletes anything.
* ``class_id`` and ``relative_path`` identify a class. Folder names repeat
  across parents (``Accounts``, ``Responses``), so a leaf name does not.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from contracts.auth import Session
from contracts.errors import AppError


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class DocClass:
    """One filing class. ``relative_path`` uses ``/`` separators and is
    relative to the root of the folder tree; ``scope`` is the table's
    description of what belongs in it."""

    class_id: str
    relative_path: str
    scope: str


@dataclass(frozen=True)
class FolderTreeReport:
    """Result of creating the tree. ``created`` and ``existing`` hold class
    ``relative_path`` values; together they name every class exactly once."""

    dest_folder: str
    created: tuple[str, ...]
    existing: tuple[str, ...]


@dataclass(frozen=True)
class ClassAssignment:
    """One entry of a document's class history. ``previous_class_id`` is empty
    for the first assignment."""

    doc_id: str
    class_id: str
    previous_class_id: str
    reviewer: str
    reason: str
    assigned_at: datetime


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class DocClassError(AppError):
    """Base class for document-class failures."""


class ClassListLoadError(DocClassError):
    """The class table is invalid (missing column, empty value, repeated
    ``class_id`` or ``relative_path`` ignoring case, or a path that is not a
    plain relative path). ``problems`` lists every one; nothing was loaded."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class UnknownClassError(DocClassError):
    """No class has that ``class_id``."""


class InvalidAssignmentError(DocClassError):
    """The reviewer or reason is blank, or the document already has that
    class."""


class FolderTreeError(DocClassError):
    """Something that is not a folder occupies a path the tree needs.
    ``blocked`` lists those relative paths; nothing was created."""

    def __init__(self, blocked: tuple[str, ...]) -> None:
        super().__init__("; ".join(blocked))
        self.blocked = blocked


# --------------------------------------------------------------------------- #
# Interfaces
# --------------------------------------------------------------------------- #


class DocClassRegistry(ABC):
    """Read-only view of the human-authored class table."""

    @abstractmethod
    def classes(self, session: Session) -> list[DocClass]:
        """Every class, sorted by ``class_id``. All or nothing.

        Raises:
            ClassListLoadError: The table is invalid.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The table could not be read.
        """

    @abstractmethod
    def get(self, session: Session, class_id: str) -> DocClass:
        """Resolve one class.

        Raises:
            UnknownClassError: No such class.
            ClassListLoadError: The table is invalid.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The table could not be read.
        """


class DocFiling(ABC):
    """Creates the class folder tree and records which class each inventory
    document has."""

    @abstractmethod
    def create_tree(self, session: Session, dest_folder: str) -> FolderTreeReport:
        """Create one folder under ``dest_folder`` for every class, with its
        parents. Safe to repeat: existing folders and their contents are left
        alone. The caller chooses a location separate from the originals.

        Raises:
            RootNotFoundError: ``dest_folder`` is not an existing directory.
            FolderTreeError: A needed path is occupied by a non-folder.
            ClassListLoadError: The table is invalid.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A folder could not be created.
        """

    @abstractmethod
    def assign(
        self, session: Session, case_id: int, doc_id: str, class_id: str, reviewer: str, reason: str
    ) -> ClassAssignment:
        """Set the primary class of one inventory document and append it to
        the history. ``reviewer`` and ``reason`` are stored stripped. The
        inventory row and the document's files are not changed. A failed call
        records nothing.

        Raises:
            InvalidAssignmentError: Blank ``reviewer`` or ``reason``, or the
                document already has ``class_id``.
            UnknownDocError: No inventory row has ``doc_id`` in this case.
            UnknownClassError: No such class.
            ClassListLoadError: The table is invalid.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The assignment could not be written.
        """

    @abstractmethod
    def assignments(self, session: Session, case_id: int) -> list[ClassAssignment]:
        """The current entry for each classified document, ordered by
        ``doc_id``. Documents never assigned are absent.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def history(self, session: Session, case_id: int, doc_id: str | None = None) -> list[ClassAssignment]:
        """Every entry in the order written, optionally for one document. An
        unknown ``doc_id`` returns an empty list.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """
