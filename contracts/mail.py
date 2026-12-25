"""Contract: mailbox import (Gmail intake).

Connects to the user's mailbox read-only, finds case-related messages, and
imports each one into the case workspace as a PDF of the headers and body
plus one file per attachment, ready for Phase 1 intake. The original message
(RFC 822, full headers) is also kept, as an ``.eml`` file in a
``MAIL_ORIGINALS_FOLDER`` subfolder: a preserved source, which normalizing
leaves where it is and intake records as ``DEFERRED`` so that no email is
classified twice. Every imported
message id is remembered so a message is never imported twice.

Credentials are the user's own OAuth client file; the implementation caches
its token outside the repository and never returns secrets through this
interface.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from typing import Sequence

from contracts.auth import Session
from contracts.errors import AppError
from contracts.progress import ProgressCallback, StopCheck
from contracts.vocab import Direction

#: Progress ``phase`` identifiers emitted by ``MailImporter.import_messages``.
MAIL_PHASE_FETCH = "fetch"
MAIL_PHASE_WRITE = "write"

#: Subfolder of the import destination that holds the original ``.eml`` files.
MAIL_ORIGINALS_FOLDER = "_Original_Messages"


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class MailAccount:
    email: str
    connected_at: datetime


@dataclass(frozen=True)
class MailQuery:
    """Search terms. ``case_number`` matches every rendering of the number;
    ``keywords`` are OR-ed; ``correspondent`` matches From or To.
    ``max_results`` of ``0`` means the implementation's default cap."""

    case_number: str = ""
    keywords: tuple[str, ...] = ()
    correspondent: str = ""
    after: date | None = None
    before: date | None = None
    max_results: int = 0


@dataclass(frozen=True)
class LastMailSearch:
    """The most recent successful ``search`` for a case, remembered so the
    caller can restore its fields. ``searched_at`` is when that search
    completed (timezone-aware UTC); a caller pre-fills the next
    ``MailQuery.after`` from its date."""

    query: MailQuery
    searched_at: datetime


@dataclass(frozen=True)
class MailSummary:
    """A message as listed by ``search``. ``imported`` is ``True`` when this
    case already holds it."""

    message_id: str
    thread_id: str
    subject: str
    from_addr: str
    to_addr: str
    sent_at: datetime | None
    direction: Direction
    attachment_count: int
    imported: bool


@dataclass(frozen=True)
class ImportedMessage:
    """What one import produced. ``files`` are absolute paths of the body
    PDF, each attachment, then the original message, in that order."""

    message_id: str
    thread_id: str
    subject: str
    from_addr: str
    to_addr: str
    sent_at: datetime | None
    direction: Direction
    imported_at: datetime
    files: tuple[str, ...]


@dataclass(frozen=True)
class ImportReport:
    """``failed`` lists message ids whose import raised; the rest proceeded."""

    case_id: int
    dest_folder: str
    started_at: datetime
    finished_at: datetime
    imported: int
    skipped: int
    failed: tuple[str, ...]


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class MailError(AppError):
    """Base class for mailbox failures."""


class CredentialsNotFoundError(MailError):
    """``credentials_path`` does not exist or is not a usable client file."""


class MailAuthError(MailError):
    """The mailbox refused the credentials or the user declined consent."""


class NotConnectedError(MailError):
    """``connect`` has not succeeded in this process (or ``disconnect`` ran)."""


class MailTransportError(MailError):
    """The mailbox could not be reached or returned an error."""


class ImportAbortedError(MailError):
    """``stop()`` returned ``True``. Messages already imported stay imported."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class MailImporter(ABC):
    """Reads a mailbox and imports messages into a case workspace."""

    @abstractmethod
    def connect(self, session: Session, credentials_path: str) -> MailAccount:
        """Authenticate read-only. May open a browser for consent.

        Raises:
            CredentialsNotFoundError: Bad path or file.
            MailAuthError: Consent refused or token rejected.
            MailTransportError: Network failure.
            SessionExpiredError: ``session`` is not valid.
        """

    @abstractmethod
    def disconnect(self, session: Session) -> None:
        """Forget the cached token. Idempotent.

        Raises:
            SessionExpiredError: ``session`` is not valid.
        """

    @abstractmethod
    def account(self, session: Session) -> MailAccount:
        """The connected account.

        Raises:
            NotConnectedError: Not connected.
            SessionExpiredError: ``session`` is not valid.
        """

    @abstractmethod
    def search(self, session: Session, case_id: int, query: MailQuery) -> list[MailSummary]:
        """Messages matching ``query``, newest first, flagged with whether
        ``case_id`` already imported them. On success the query is remembered
        as the case's ``last_search``.

        Raises:
            NotConnectedError: Not connected.
            MailTransportError: The mailbox failed.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The import ledger could not be read.
        """

    @abstractmethod
    def import_messages(
        self,
        session: Session,
        case_id: int,
        message_ids: Sequence[str],
        dest_folder: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> ImportReport:
        """Import each message into ``dest_folder``. Already-imported ids are
        counted as ``skipped``; per-message failures are counted in ``failed``
        and do not abort the run. Progress phases: ``MAIL_PHASE_FETCH``,
        ``MAIL_PHASE_WRITE``.

        Raises:
            NotConnectedError: Not connected.
            RootNotFoundError: ``dest_folder`` is not an existing directory.
            ImportAbortedError: ``stop()`` returned ``True``.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The ledger could not be written.
        """

    @abstractmethod
    def imported(self, session: Session, case_id: int) -> list[ImportedMessage]:
        """Everything imported into the case, in import order.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The ledger could not be read.
        """

    @abstractmethod
    def prune_missing(self, session: Session, case_id: int) -> int:
        """Forget imports whose files are gone, so they can be imported again.

        Deletes this case's import records whose ``files`` no longer exist on
        disk (the body PDF and every attachment missing, the preserved original
        aside; a record with any of them left is kept) and
        returns how many were deleted. Afterwards ``search`` reports those
        messages as not imported and ``import_messages`` imports them again.
        Does not need a connection.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The ledger could not be read or written.
        """

    @abstractmethod
    def last_search(self, session: Session, case_id: int) -> LastMailSearch | None:
        """The case's most recent successful ``search``, or ``None`` if the
        case has never been searched. Survives a restart. Does not need a
        connection.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """
