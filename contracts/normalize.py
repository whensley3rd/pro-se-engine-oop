"""Contract: folder normalization (cataloging Phase 0).

Turns a messy source folder into a flat tree of searchable PDFs under the
case workspace, keeping a chain-of-custody manifest: flatten, unzip,
convert non-PDFs to PDF, OCR scanned PDFs. The source tree is never
modified; archives and pre-conversion originals are *copied* into the
workspace's originals area before anything is derived from them.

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

    ``output_path`` is empty when the file produced no normalized output
    (unsupported type, or a failure recorded in ``notes``). ``last_step`` is
    the final step that touched it: ``FLATTEN`` means copied unchanged.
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
    """Summary of one ``normalize`` run."""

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
    failed_sources: tuple[str, ...]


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
        """Run the pipeline over ``source_root``. Per-file failures are
        recorded in the manifest and ``failed_sources``; they do not abort
        the run. Progress ``phase`` values are ``NormalizeStep`` values.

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
