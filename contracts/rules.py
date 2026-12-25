"""Contract: the case rule library (layer 3) and rule dry-runs.

Rules are human-authored and versioned (SCANNER section 11). Nothing here is
ever called by the classifier to *create* a rule; the classifier only reads
``ACTIVE`` rules at run start. A new version is always written as a
``DRAFT``; activation is a separate explicit step, normally after a dry-run
(SCANNER section 12). A rule is never deleted: retiring keeps it with
``status = RETIRED``.

The production library is stored as YAML, one ``<rule_id>.v<n>.yaml`` file per
version and one folder per case (owner decision, 2026-12-24). The files are
re-read on every call, so a human may add a new version file by hand, as a
``draft``. A stored version's definition is never edited, and its lifecycle
fields are set only by the application (a hand-changed one is written back).
An unreadable file, an edited definition or a new non-draft version makes the
library raise ``StorageError`` naming the file. When the index is empty (a lost
database) the files are taken as they are. A
``rule_id`` must therefore be usable as a file name, and two ids may not differ
only in letter case.

Validation at authoring time (``CATALOGING_RULES_DESIGN`` section 5):
``doc_type`` exists in the registry; every fixed field is declared by that
doc-type; the required terms cover the doc-type's minimum anchor classes;
between ``MIN_REQUIRED_TERMS`` and ``MAX_REQUIRED_TERMS`` required terms; and
every ``{template_variable}`` resolves to a non-empty case setting.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from contracts.auth import Session
from contracts.errors import AppError
from contracts.vocab import EventDateBasis, MatchMode, PrivilegeClass, RuleStatus

MIN_REQUIRED_TERMS = 1
MAX_REQUIRED_TERMS = 6


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RuleTerm:
    """One anchor term as authored. ``text`` may contain ``{template}``
    variables. ``anchor_class`` is empty for forbidden terms."""

    text: str
    anchor_class: str = ""
    match_mode: MatchMode = MatchMode.LITERAL_WORD_BOUNDARY


@dataclass(frozen=True)
class RuleDefinition:
    """What a human authors. ``fields`` are fixed values the rule asserts per
    the doc-type's declared shape; ``extractors`` map a field to an extractor
    spec string. ``test_examples`` / ``known_non_matches`` hold ``file_id``\\s."""

    rule_id: str
    doc_type: str
    required: tuple[RuleTerm, ...]
    forbidden: tuple[RuleTerm, ...] = ()
    fields: tuple[tuple[str, str], ...] = ()
    extractors: tuple[tuple[str, str], ...] = ()
    event_date_basis_override: EventDateBasis | None = None
    privilege_class_override: PrivilegeClass | None = None
    notes: str = ""
    test_examples: tuple[str, ...] = ()
    known_non_matches: tuple[str, ...] = ()


@dataclass(frozen=True)
class Rule:
    """One stored version of a rule."""

    definition: RuleDefinition
    version: int
    status: RuleStatus
    created_at: datetime
    created_by: str
    modified_at: datetime | None = None
    modified_by: str = ""
    retired_at: datetime | None = None
    retired_reason: str = ""

    @property
    def rule_id(self) -> str:
        return self.definition.rule_id


@dataclass(frozen=True)
class AnchorHit:
    """Where one required term matched, for audit (SCANNER section 10)."""

    term: str
    normalized_term: str
    page: int
    line: int
    char_start: int
    char_end: int
    match_mode: MatchMode
    anchor_class: str


@dataclass(frozen=True)
class DryRunMatch:
    """One file the dry-run rule would match. ``already_matched_by`` lists
    active rules that also match it (a CONFLICT if activated)."""

    file_id: str
    anchors: tuple[AnchorHit, ...]
    already_matched_by: tuple[str, ...]
    extractor_success: tuple[tuple[str, bool], ...]
    false_positive_risk: bool


@dataclass(frozen=True)
class DryRunReport:
    """SCANNER section 12. ``extractor_success_rate`` is ``None`` when the
    rule declares no extractors."""

    rule_id: str
    version: int
    files_checked: int
    matches: tuple[DryRunMatch, ...]
    new_conflicts: int
    extractor_success_rate: float | None


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class RuleError(AppError):
    """Base class for rule-library failures."""


class InvalidRuleError(RuleError):
    """The definition failed validation. ``problems`` names each failure
    (machine text), including the rule id and the offending term or field."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class UnknownRuleError(RuleError):
    """No rule has that id in this case."""


class RuleStateError(RuleError):
    """The lifecycle transition is not allowed from the rule's current status
    (activating a retired rule, retiring a draft, activating an already
    active version)."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class RuleLibrary(ABC):
    """Authors, validates, dry-runs and activates versioned rules for a case."""

    @abstractmethod
    def rules(self, session: Session, case_id: int, status: RuleStatus | None = None) -> list[Rule]:
        """The current (highest) version of every rule, sorted by id,
        optionally filtered by status.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library could not be read.
        """

    @abstractmethod
    def get_rule(self, session: Session, case_id: int, rule_id: str) -> Rule:
        """The current version of one rule.

        Raises:
            UnknownRuleError: No such rule.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library could not be read.
        """

    @abstractmethod
    def history(self, session: Session, case_id: int, rule_id: str) -> list[Rule]:
        """Every stored version, oldest first.

        Raises:
            UnknownRuleError: No such rule.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library could not be read.
        """

    @abstractmethod
    def author(self, session: Session, case_id: int, definition: RuleDefinition, actor: str) -> Rule:
        """Store a validated definition as a new ``DRAFT`` version: version 1
        for a new id, otherwise one more than the highest existing version.
        Existing versions are untouched. Logged as ``RULE_AUTHORED`` or
        ``RULE_MODIFIED``.

        Raises:
            InvalidRuleError: Validation failed; nothing stored.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library could not be written.
        """

    @abstractmethod
    def dry_run(
        self, session: Session, case_id: int, rule_id: str, file_ids: Sequence[str] | None = None
    ) -> DryRunReport:
        """Apply the current version (draft or active) to ``file_ids``, or to
        every queued file in the case when ``None``. Writes nothing.

        Raises:
            UnknownRuleError: No such rule.
            UnknownFileError: A listed file is not in the case.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: Files or the library could not be read.
        """

    @abstractmethod
    def activate(self, session: Session, case_id: int, rule_id: str, actor: str) -> Rule:
        """Promote the current ``DRAFT`` version to ``ACTIVE``; any previously
        active version of the same rule becomes ``RETIRED``. Logged. Versions
        created by ``RuleAuthoring`` require that service's confirmed,
        exact-version dry-run prerequisite; calling this method cannot bypass it.

        Raises:
            RuleStateError: The current version is not a draft, or its
                click-authoring prerequisite has not been met.
            InvalidRuleError: The draft (possibly written by hand) fails validation.
            UnknownRuleError: No such rule.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library could not be written.
        """

    @abstractmethod
    def retire(self, session: Session, case_id: int, rule_id: str, actor: str, reason: str) -> Rule:
        """Retire the current ``ACTIVE`` version with a reason. Logged as
        ``RULE_RETIRED``. The file is kept.

        Raises:
            RuleStateError: The current version is not active.
            UnknownRuleError: No such rule.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The library could not be written.
        """
