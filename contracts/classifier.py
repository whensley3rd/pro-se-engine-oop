"""Contract: the Phase 3 classifier. Rule-driven, pause-on-unknown, proposals only.

The runtime contract (``SCANNER_OPERATING_RULES`` sections 1, 2, 9, 13) is
encoded structurally:

* A run **starts only** when every template variable is set, the registry
  loads and every active rule validates. Otherwise ``start`` raises and no
  file is read.
* Exactly one active rule must match for a ``MATCHED`` proposal. Zero
  matches is ``UNKNOWN``, several is ``CONFLICT``, one match with a failed
  required extractor is ``INCOMPLETE``, and a file the OCR gate rejects is
  ``OCR_PROBLEM`` (never presented as an unknown).
* The classifier **pauses** on ``UNKNOWN``, ``INCOMPLETE``
  and on ``CONFLICT`` for a high-risk doc-type. An ``OCR_PROBLEM`` never
  pauses: its proposal joins the review queue and the run goes on (owner
  decision, 2026-12-24). ``step`` returns the pause;
  the human answers through ``resolve`` with one of three resolutions. Rule
  authoring is *not* a resolution: it happens on ``RuleLibrary`` and the
  human then answers ``RELOAD``.
* Every file processed gets a proposal row, whatever the outcome. There is
  **no method on this ABC that writes the inventory**; promotion lives on
  ``contracts.proposals.ProposalReview``.
* Nothing is derived from a filename or folder path. The pause payload shows
  the original filename for the human's reference only.
* Text comes from the PDF text layer for ``pdf_text`` / ``pdf_scanned`` and is
  read natively from the file for ``text_doc`` (including the office and
  e-mail files in ``contracts.normalize.PASS_THROUGH_EXTENSIONS``). Office
  text extraction lives here, not in the normalizer.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Sequence

from contracts.auth import Session
from contracts.errors import AppError
from contracts.vocab import MatchStatus, Medium, OcrQualityStatus


class RunStatus(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETE = "complete"
    ABORTED = "aborted"


class PauseReason(str, Enum):
    NO_RULE_MATCHED = "no_rule_matched"
    CONFLICT = "conflict"
    INCOMPLETE = "incomplete"
    OCR_PROBLEM = "ocr_problem"


class Resolution(str, Enum):
    """What the human may answer at a pause (SCANNER section 4 d, 4 e, and
    "reload after I edit the rules")."""

    SKIP = "skip"
    RELOAD = "reload"
    ABORT = "abort"


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RuleDiagnostic:
    """Partial-match diagnostics for one rule against the paused file
    (SCANNER section 3 item 5)."""

    rule_id: str
    matched_terms: int
    total_terms: int
    missing_terms: tuple[str, ...]
    forbidden_hit: str | None


@dataclass(frozen=True)
class TextHint:
    """A text feature and the doc-types it *may* indicate (SCANNER section 3
    item 6). Display-only; implementations never act on hints."""

    feature: str
    doc_types: tuple[str, ...]


@dataclass(frozen=True)
class PausePayload:
    """The seven items SCANNER section 3 requires, in order, as raw data.

    ``text_pages`` holds the first ``first_pages_ocr_window`` pages of text
    (or all pages of a short document). ``conflicting_rule_ids`` is set for
    ``CONFLICT``; ``missing_fields`` for ``INCOMPLETE``.
    """

    file_id: str
    original_filename: str
    medium: Medium
    ocr_char_count: int
    pages: int | None
    ocr_quality_status: OcrQualityStatus
    text_pages: tuple[str, ...]
    diagnostics: tuple[RuleDiagnostic, ...]
    hints: tuple[TextHint, ...]
    reason: PauseReason
    conflicting_rule_ids: tuple[str, ...]
    missing_fields: tuple[str, ...]
    position: int
    total: int
    active_rule_count: int


@dataclass(frozen=True)
class ClassifierRun:
    """State of one run. ``counts`` tallies proposals by ``MatchStatus``."""

    run_id: str
    case_id: int
    started_at: datetime
    finished_at: datetime | None
    status: RunStatus
    processed: int
    total: int
    paused_at_file_id: str | None
    counts: tuple[tuple[MatchStatus, int], ...]


@dataclass(frozen=True)
class StepResult:
    """``pause`` is set exactly when ``run.status is RunStatus.PAUSED``."""

    run: ClassifierRun
    pause: PausePayload | None


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class ClassifierError(AppError):
    """Base class for classifier failures."""


class RunStartError(ClassifierError):
    """The run-start checklist (SCANNER section 15) failed; nothing was
    touched. ``problems`` lists every failure (machine text)."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class MissingTemplateVariablesError(RunStartError):
    """One or more of the eight template variables is empty. ``missing``
    names them."""

    def __init__(self, missing: tuple[str, ...]) -> None:
        super().__init__(tuple(f"template variable empty: {m}" for m in missing))
        self.missing = missing


class UnknownRunError(ClassifierError):
    """No run has that id in this case."""


class RunStateError(ClassifierError):
    """The call does not fit the run's status: ``resolve`` on a run that is
    not paused, ``pending_pause`` on a run that is not paused, ``step`` on a
    finished run, ``resume`` on a run that was not aborted."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class Classifier(ABC):
    """Drives one classification run at a time per case, pausing on unknowns."""

    @abstractmethod
    def pause(self, session: Session, run_id: str) -> PausePayload:
        """Read the current pause without resolving it.

        Raises:
            RunStateError: The run is not paused.
            UnknownRunError: No such run.
            SessionExpiredError: The session is invalid.
            StorageError: The run could not be read.
        """

    @abstractmethod
    def start(self, session: Session, case_id: int, file_ids: Sequence[str] | None = None) -> ClassifierRun:
        """Create a run over ``file_ids`` (or, when ``None``, every ``QUEUED``
        and ``OCR_PROBLEM`` file in the case). Runs the start checklist and reads no file.
        Returns a ``RUNNING`` run with ``processed == 0``.

        Raises:
            MissingTemplateVariablesError: A template variable is empty.
            RunStartError: The registry or an active rule is invalid.
            UnknownFileError: A listed file is not in the case.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library, registry or inventory could not be read.
        """

    @abstractmethod
    def step(self, session: Session, run_id: str) -> StepResult:
        """Process files in order until the next pause or the end of the
        run. Each processed file gets exactly one proposal row.

        Raises:
            RunStateError: The run is paused, complete or aborted.
            UnknownRunError: No such run.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A file or the proposals store could not be accessed.
        """

    @abstractmethod
    def pending_pause(self, session: Session, run_id: str) -> PausePayload:
        """Return a paused run's payload without advancing or resolving it.

        Available after restarting the application. Implementations may
        reconstruct the payload from the stored run and current file/rules.

        Raises:
            RunStateError: The run is not paused.
            RunStartError: Reconstructing the pause failed the start checklist.
            UnknownRunError: No such run.
            UnknownFileError: The paused file is no longer in the case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The run, file or catalog could not be read.
        """

    @abstractmethod
    def resolve(self, session: Session, run_id: str, resolution: Resolution) -> StepResult:
        """Answer the current pause and continue.

        ``SKIP`` records the paused file as ``unknown_pending_review`` (or
        keeps its ``OCR_PROBLEM`` proposal) and continues to the next pause.
        ``RELOAD`` re-reads the registry and rule library, re-checks the
        paused file *and every file skipped earlier in this run* (backfill
        is append-only: a new proposal row, the old one kept), then
        continues. If the reload fails validation the run stays paused with
        the same payload and ``RunStartError`` is raised. ``ABORT`` ends the
        run as ``ABORTED`` at the paused file.

        Raises:
            RunStateError: The run is not paused.
            RunStartError: ``RELOAD`` failed; run unchanged.
            UnknownRunError: No such run.
            SessionExpiredError: ``session`` is not valid.
            StorageError: A file or the proposals store could not be accessed.
        """

    @abstractmethod
    def resume(self, session: Session, run_id: str) -> StepResult:
        """Continue an ``ABORTED`` run from the file it stopped at, skipping
        files already resolved in that run. Runs the start checklist again.

        Raises:
            RunStateError: The run was not aborted.
            RunStartError: The start checklist failed.
            UnknownRunError: No such run.
            SessionExpiredError: ``session`` is not valid.
            StorageError: See ``step``.
        """

    @abstractmethod
    def runs(self, session: Session, case_id: int) -> list[ClassifierRun]:
        """Every run for the case, newest first.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """
