"""Contract: file intake (cataloging Phase 1) and routing (Phase 2).

Phase 1 is *content-blind*: one row per physical file, recording provenance,
hash, medium and OCR quality. No identification, no ``doc_type`` guess, no
event date. That is why ``FileRecord`` has no such fields; adding one here is
a contract violation, not an extension (``CATALOGING_REVISION_SPEC`` section
3, Lesson L14).

Binding behaviour every implementation must honour:

* **Originals are immutable.** Intake reads the tree under ``root``; it never
  writes, moves, renames or creates anything inside it.
* **Stable ids.** A file is identified by ``(sha256, original_path)``. Running
  intake again over the same tree creates no new rows; it refreshes
  ``last_seen``. Two byte-identical files at different paths are two rows
  with the same ``sha256``. A ``file_id`` is never reused.
* **Routing by medium, never by content.** ``pdf_text``, ``pdf_scanned`` and
  ``text_doc`` are ``QUEUED`` unless the OCR gate reports ``EMPTY_TEXT`` or
  ``OCR_ERROR`` (then ``OCR_PROBLEM``); every other medium is ``DEFERRED``.
* **Nothing is derived from the filename** except the medium, which the spec
  allows to use the extension together with magic bytes.
* **Office and e-mail files are text documents.** A file whose extension is in
  ``contracts.normalize.PASS_THROUGH_EXTENSIONS`` (``.docx``, ``.xlsx``,
  ``.pptx``, ``.eml``) is ``text_doc``; the classifier reads its text natively.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from contracts.auth import Session
from contracts.errors import AppError
from contracts.progress import ProgressCallback, StopCheck
from contracts.vocab import Medium, OcrQualityStatus, Phase2Status, SourceContext

#: Progress ``phase`` identifiers emitted by ``FileIntake.intake``.
INTAKE_PHASE_WALK = "walk"
INTAKE_PHASE_HASH = "hash"
INTAKE_PHASE_OCR_GATE = "ocr_gate"


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FileRecord:
    """One row of ``File_Inventory``.

    ``file_id`` is opaque to callers but zero-padded so that lexical order is
    creation order (``F000001``, ``F000002``, ...); ids are never reused.
    ``pages``, ``ocr_char_count_first5pages`` and ``ocr_chars_per_page_avg``
    are ``None`` when the implementation cannot read the file's text (it then
    records ``ocr_quality_status = NEEDS_REVIEW``). ``original_path`` is
    absolute. ``batch_id`` is the batch that *first* recorded the file.
    Timestamps are timezone-aware UTC.
    """

    file_id: str
    case_id: int
    sha256: str
    intake_date: datetime
    last_seen: datetime
    original_path: str
    original_filename: str
    medium: Medium
    mime_type: str
    byte_size: int
    pages: int | None
    ocr_quality_status: OcrQualityStatus
    ocr_char_count_first5pages: int | None
    ocr_chars_per_page_avg: float | None
    needs_reocr: bool
    source_context: SourceContext
    batch_id: str
    phase2_status: Phase2Status
    notes: str = ""


@dataclass(frozen=True)
class IntakeBatch:
    """Summary of one ``intake`` run.

    ``files_seen == files_new + files_updated``. ``files_deferred`` and
    ``files_ocr_problem`` count every file seen in *this* run whose
    ``phase2_status`` is ``DEFERRED`` / ``OCR_PROBLEM``, including files
    already known from earlier batches.
    """

    batch_id: str
    case_id: int
    root: str
    source_context: SourceContext
    started_at: datetime
    finished_at: datetime
    files_seen: int
    files_new: int
    files_updated: int
    files_deferred: int
    files_ocr_problem: int


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class IntakeError(AppError):
    """Base class for intake failures."""


class RootNotFoundError(IntakeError):
    """``root`` does not exist or is not a directory."""


class UnknownFileError(IntakeError):
    """No file with that ``file_id`` exists in the case."""


class IntakeAbortedError(IntakeError):
    """``stop()`` returned ``True``. Rows already recorded stay recorded."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class FileIntake(ABC):
    """Walks a tree of originals and records one ``FileRecord`` per file.

    Case existence is checked through the injected ``CaseRegistry``; an
    unknown ``case_id`` raises ``contracts.cases.CaseNotFoundError``.
    """

    @abstractmethod
    def intake(
        self,
        session: Session,
        case_id: int,
        root: str,
        source_context: SourceContext,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> IntakeBatch:
        """Record every regular file under ``root`` (recursively, symlinks not
        followed) for ``case_id``. Idempotent: re-running over the same tree
        adds no rows. Progress phases: ``INTAKE_PHASE_WALK``,
        ``INTAKE_PHASE_HASH``, ``INTAKE_PHASE_OCR_GATE``.

        Raises:
            RootNotFoundError: ``root`` is not an existing directory.
            CaseNotFoundError: No such case.
            IntakeAbortedError: ``stop()`` returned ``True``.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A file could not be read or a row could not be persisted.
        """

    @abstractmethod
    def files(
        self,
        session: Session,
        case_id: int,
        batch_id: str | None = None,
        limit: int = 100,
    ) -> list[FileRecord]:
        """Up to ``limit`` records for the case, oldest ``file_id`` first,
        optionally only those *first recorded* in ``batch_id``.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def get_file(self, session: Session, case_id: int, file_id: str) -> FileRecord:
        """Resolve one record.

        Raises:
            CaseNotFoundError: No such case.
            UnknownFileError: No such file in this case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def batches(self, session: Session, case_id: int) -> list[IntakeBatch]:
        """Every batch run for the case, newest first.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """
