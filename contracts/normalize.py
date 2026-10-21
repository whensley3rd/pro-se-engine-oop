"""Contract: folder normalization (cataloging Phase 0).

Turns a messy source folder into a flat tree of searchable PDFs under the
case workspace, keeping a chain-of-custody manifest: flatten, unzip,
convert non-PDFs to PDF, OCR scanned PDFs. The source tree is never
modified; archives and pre-conversion originals are *copied* into the
workspace's originals area before anything is derived from them.

Office and e-mail files (``PASS_THROUGH_EXTENSIONS``) are not converted:
they are copied unchanged into the normalized tree. The normalizer never
extracts their text; intake routes them as ``Medium.TEXT_DOC`` and the
classifier reads their text natively when it classifies them.

The case workspace is the case's ``CaseSettings.workspace_path``; when that
is empty the implementation uses its own default location. Either way
``NormalizeReport.normalized_root`` says where the output went.

Idempotent: a source file whose sha256 is already in the manifest is
skipped on re-run, so interrupting and re-running is safe.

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


#: Extensions (lower case) that ``normalize`` copies through unchanged instead
#: of converting. Their text is read on the classifier side, not here.
PASS_THROUGH_EXTENSIONS: frozenset[str] = frozenset({".docx", ".xlsx", ".pptx", ".eml"})


class NormalizeStep(str, Enum):
    """Pipeline steps; also the progress ``phase`` identifiers."""

    FLATTEN = "flatten"
    UNZIP = "unzip"
    CONVERT = "convert"
    OCR = "ocr"
    MANIFEST = "manifest"


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ManifestEntry:
    """Chain of custody for one source file.

    ``source_path`` is the file's path in the source tree. For a member of
    an archive, which never existed in the source tree, it is the extracted
    copy's path in the workspace and ``notes`` names the archive it came
    from. ``output_path`` is empty when the file produced no normalized
    output (unsupported type, an archive, or a failure recorded in
    ``notes``). ``last_step`` is the final step that touched it: ``FLATTEN``
    means copied unchanged, which is how a pass-through file (see
    ``PASS_THROUGH_EXTENSIONS``) is recorded, with its copy as ``output_path``.
    """

    source_path: str
    source_sha256: str
    output_path: str
    output_sha256: str
    last_step: NormalizeStep
    recorded_at: datetime
    notes: str = ""


@dataclass(frozen=True)
class NormalizeReport:
    """Summary of one ``normalize`` run.

    Every source file lands in exactly one bucket. ``files_skipped`` counts
    sources already in the manifest (or duplicating one seen earlier in the
    run); ``files_unsupported`` counts types the pipeline cannot turn into a
    PDF, which get a manifest row with an empty ``output_path``.
    ``files_passed_through`` counts ``PASS_THROUGH_EXTENSIONS`` files copied
    unchanged; ``files_copied`` counts PDFs copied unchanged.
    """

    case_id: int
    source_root: str
    normalized_root: str
    started_at: datetime
    finished_at: datetime
    files_copied: int
    archives_extracted: int
    files_converted: int
    files_ocred: int
    files_skipped: int
    files_unsupported: int
    failed_sources: tuple[str, ...]
    files_passed_through: int = 0


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class NormalizeError(AppError):
    """Base class for normalization failures."""


class SourceNotFoundError(NormalizeError):
    """``source_root`` does not exist or is not a directory."""


class ToolUnavailableError(NormalizeError):
    """A required external tool (OCR engine, converter) is not installed.
    ``tool`` names it."""

    def __init__(self, tool: str) -> None:
        super().__init__(tool)
        self.tool = tool


class NormalizeAbortedError(NormalizeError):
    """``stop()`` returned ``True``. Manifest rows already written stay written."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class Normalizer(ABC):
    """Copies, extracts, converts and OCRs a source tree into the case workspace."""

    @abstractmethod
    def normalize(
        self,
        session: Session,
        case_id: int,
        source_root: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> NormalizeReport:
        """Run the pipeline over ``source_root`` into the case workspace
        (``CaseSettings.workspace_path``, or the implementation's default
        when empty). Per-file failures are recorded in the manifest and
        ``failed_sources``; they do not abort the run. Progress ``phase``
        values are ``NormalizeStep`` values; ``done_bytes``/``total_bytes``
        report source bytes processed against the run's source bytes.

        Raises:
            SourceNotFoundError: ``source_root`` is not an existing directory.
            CaseNotFoundError: No such case.
            ToolUnavailableError: A required tool is missing; nothing is written.
            NormalizeAbortedError: ``stop()`` returned ``True``.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The workspace could not be written.
        """

    @abstractmethod
    def manifest(self, session: Session, case_id: int) -> list[ManifestEntry]:
        """Every manifest row for the case, in the order recorded.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The manifest could not be read.
        """
