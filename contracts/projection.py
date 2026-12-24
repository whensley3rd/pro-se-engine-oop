"""Contract: descriptive copies of reviewed documents, arranged in folders.

Names and folders come only from the reviewed inventory and the case's
``filename_template``. Originals are copied, never moved or changed, and
nothing already in the destination is overwritten or deleted, so a projection
can be run again at any time.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

from contracts.auth import Session
from contracts.errors import AppError

#: Placeholders ``filename_template`` may use.
FILENAME_FIELDS: tuple[str, ...] = ("event_date", "doc_type", "custodian", "doc_id", "original_stem")
#: Top folders of a projection.
PROJECTION_VIEWS: tuple[str, ...] = ("by_type", "by_date", "by_custodian")


class ProjectionState(str, Enum):
    NEW = "new"  # to be copied, or copied by this call
    PRESENT = "present"  # already there with the same content
    CONFLICT = "conflict"  # a different file has the name; left alone
    MISSING = "missing"  # the original is gone or has changed; nothing copied


@dataclass(frozen=True)
class ProjectedFile:
    """``target`` is relative to the destination folder, with ``/``."""

    doc_id: str
    source: str
    target: str
    state: ProjectionState


@dataclass(frozen=True)
class ProjectionReport:
    dest_folder: str
    files: tuple[ProjectedFile, ...]
    committed: bool


class ProjectionError(AppError):
    """Base class for projection failures."""


class InvalidTemplateError(ProjectionError):
    """``filename_template`` is blank, malformed, or uses an unknown name, or
    omits ``{doc_id}`` so that two documents could share a name."""


class ProjectionFolderError(ProjectionError):
    """The destination is blank or is not an existing folder."""


class Projector(ABC):
    @abstractmethod
    def project(self, session: Session, case_id: int, dest_folder: str, commit: bool = False) -> ProjectionReport:
        """List, and with ``commit`` make, one copy per view of every ``active``
        inventory document.

        Raises:
            ProjectionFolderError, InvalidTemplateError, CaseNotFoundError,
            SessionExpiredError, StorageError.
        """
