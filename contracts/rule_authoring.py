"""Human-only PDF click input for draft rules; never a classifier resolution.

Every operation validates the session first. Drafts are scoped to their creator,
case and an UNKNOWN/INCOMPLETE pause. Closing the editor changes no run state.
Coordinates are pixels in the rendered page, with a top-left origin.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

from contracts.auth import Session
from contracts.registry import DocType
from contracts.rules import DryRunReport, Rule, RuleDefinition, RuleError


class ClickTarget(str, Enum):
    REQUIRED = "required"
    FORBIDDEN = "forbidden"
    FIELD = "field"


@dataclass(frozen=True)
class PdfRulePage:
    page: int
    page_count: int
    width: int
    height: int
    png: bytes


@dataclass(frozen=True)
class ExtractorSelfTest:
    field: str
    expected: str
    actual: str | None
    passed: bool


@dataclass(frozen=True)
class ClickRuleDraft:
    draft_id: str
    file_id: str
    doc_type: DocType
    definition: RuleDefinition
    self_tests: tuple[ExtractorSelfTest, ...] = ()
    confirmed_version: int | None = None


class RuleAuthoringError(RuleError):
    """Invalid selection/target, failed self-test, stale draft or invalid pause."""


class RuleAuthoring(ABC):
    """Session-bound editor drafts; only confirmation writes a rule version.

    All methods may raise SessionExpiredError, CaseNotFoundError, StorageError
    and RuleAuthoringError. Registry/rule validation errors propagate unchanged.
    Neither page geometry nor clicks are stored as fingerprint-based anchors.
    """

    @abstractmethod
    def doc_types(self, session: Session) -> list[DocType]:
        """Return registry choices; may raise RegistryLoadError."""

    @abstractmethod
    def begin(
        self, session: Session, case_id: int, run_id: str, rule_id: str, doc_type: str
    ) -> ClickRuleDraft:
        """Open an empty draft at UNKNOWN/INCOMPLETE; unknown ids are rejected."""

    @abstractmethod
    def page(self, session: Session, draft_id: str, page: int) -> PdfRulePage:
        """Render a one-based PDF page without modifying the original."""

    @abstractmethod
    def select(
        self, session: Session, draft_id: str, page: int,
        box: tuple[float, float, float, float], target: ClickTarget, name: str = "",
    ) -> ClickRuleDraft:
        """Click a word or drag a text range into a draft.

        Required targets need an allowed anchor class in ``name``; field
        targets need a declared registry field. Fields generate a contextual
        regex and must re-extract exactly the selected value using the runtime
        extractor semantics. No text, invalid targets and failed tests raise
        RuleAuthoringError without changing the draft.
        """

    @abstractmethod
    def edit(self, session: Session, draft_id: str, definition: RuleDefinition) -> ClickRuleDraft:
        """Replace editable draft content and re-test all clicked field values.

        Rule id/doc-type cannot change. Edits invalidate confirmation/dry-run.
        Incomplete rules may be edited; full validation occurs on confirmation.
        """

    @abstractmethod
    def confirm(self, session: Session, draft_id: str, actor: str) -> Rule:
        """Validate/self-test and save DRAFT; log RULE_AUTHORED_CLICK.

        Save the version, its activation prerequisite and click audit atomically.
        Raises InvalidRuleError on invalid definitions. No activation or reload.
        """

    @abstractmethod
    def dry_run(self, session: Session, draft_id: str) -> DryRunReport:
        """Dry-run the confirmed exact version over the case's queued files."""

    @abstractmethod
    def activate(self, session: Session, draft_id: str, actor: str) -> Rule:
        """Activate only the unchanged confirmed version after its dry-run.

        A new edit/version or failed dry-run invalidates the prerequisite.
        The run remains paused until the human explicitly chooses Reload.
        """
