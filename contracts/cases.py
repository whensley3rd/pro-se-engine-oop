"""Contract: case workspaces and their settings.

A workspace is the unit every other cataloging feature is scoped to: files,
proposals, rules and searches all carry a ``case_id``. Its settings hold the
eight rule-template variables (``CATALOGING_RULES_DESIGN`` section 10.5) and
the configurable thresholds (``CATALOGING_REVISION_SPEC`` section 4,
``Settings``). No magic numbers in code: the thresholds live here.

Every method except ``canonical_case_number`` takes the caller's ``Session``
and raises ``SessionExpiredError`` if the authenticator no longer recognises
it. Session validation happens before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from contracts.auth import Session
from contracts.errors import AppError

#: The eight rule-template variables, keyed as they appear in rules. Any one
#: of them being empty is a hard stop for the classifier (SCANNER section 15.4).
TEMPLATE_VARIABLES: tuple[str, ...] = (
    "plaintiff_name",
    "defendant_name",
    "plaintiff_counsel",
    "plaintiff_firm",
    "defendant_counsel",
    "defendant_firm",
    "judge_name",
    "case_no",
)

#: The single authoritative default (``CATALOGING_REVISION_SPEC`` section 4).
DEFAULT_CONFIDENCE_THRESHOLD = 0.85


# --------------------------------------------------------------------------- #
# Data contracts
#: Names a projected copy is built from; see ``contracts.Projector``.
DEFAULT_FILENAME_TEMPLATE = "{event_date}_{doc_type}_{custodian}_{doc_id}"

# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Case:
    """A workspace for one case or a named collection of cases.

    ``case_number`` is canonical for a court case, empty for a named workspace.
    ``workspace_name`` is the collection's label. Stable ids scope saved searches
    and other records in either kind of workspace.
    """

    id: int
    case_number: str
    created_at: datetime
    workspace_name: str = ""

    @property
    def display_name(self) -> str:
        return self.workspace_name or self.case_number

    @property
    def folder_name(self) -> str:
        """Path-safe default folder; existing court-case paths remain unchanged."""
        return self.case_number or f"Workspace{self.id}"


@dataclass(frozen=True)
class CaseSettings:
    """Per-case configuration.

    Template variables are stored in *display order* (``Winston Hensley``),
    the form that matches real documents (spec-gate decision Q1). ``case_no``
    is the rule-matching form and defaults to the case's canonical number.
    Thresholds carry the spec defaults. ``workspace_path`` is the folder that
    holds everything derived for this case (the normalizer's ``_Intake``
    tree); empty means the implementation's default location.
    """

    plaintiff_name: str = ""
    defendant_name: str = ""
    plaintiff_counsel: str = ""
    plaintiff_firm: str = ""
    defendant_counsel: str = ""
    defendant_firm: str = ""
    judge_name: str = ""
    case_no: str = ""
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD
    ocr_empty_text_threshold: int = 50
    ocr_low_text_threshold: int = 500
    ocr_low_text_per_page_threshold: int = 100
    first_pages_ocr_window: int = 5
    original_ledger_path: str = ""
    working_ledger_path: str = ""
    workspace_path: str = ""
    filename_template: str = DEFAULT_FILENAME_TEMPLATE

    def template_variables(self) -> dict[str, str]:
        """The eight template variables as ``{name: value}``."""
        return {name: getattr(self, name) for name in TEMPLATE_VARIABLES}

    def missing_template_variables(self) -> tuple[str, ...]:
        """Names of template variables that are empty or whitespace."""
        return tuple(n for n, v in self.template_variables().items() if not v.strip())


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class CaseError(AppError):
    """Base class for case-workspace failures."""


class InvalidCaseNumberError(CaseError):
    """The text is not a recognisable NC case number in any accepted rendering."""


class CaseNotFoundError(CaseError):
    """No case has the given ``case_id``."""


class CaseAlreadyExistsError(CaseError):
    """A case with the same canonical number already exists."""


class InvalidWorkspaceNameError(CaseError):
    """A workspace name is blank or contains a control character."""


class WorkspaceAlreadyExistsError(CaseError):
    """A named workspace with the same stripped label already exists."""


class InvalidSettingsError(CaseError):
    """A threshold is out of range (negative count, confidence outside ``0..1``,
    OCR window below ``1``)."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class CaseRegistry(ABC):
    """Creates court-case or named collection workspaces and their settings."""

    @abstractmethod
    def canonical_case_number(self, text: str) -> str:
        """Normalise any accepted rendering of an NC case number.

        Canonical form (spec-gate decision Q2): two-digit year, upper-case
        type letters, six-digit zero-padded sequence, then ``-`` and the
        three-digit county code when one is present. ``20-CVD-6144`` becomes
        ``20CVD006144``; ``20 cvd 006144-590`` becomes ``20CVD006144-590``.
        Pure: takes no session and touches no storage.

        Raises:
            InvalidCaseNumberError: ``text`` is not a case number.
        """

    @abstractmethod
    def create_case(self, session: Session, case_number: str) -> Case:
        """Create a workspace. The stored number is the canonical form and the
        new case's settings start with ``case_no`` set to it and every other
        template variable empty.

        The county code is an optional qualifier: a number without one names
        the same case as that number in any county, so either form blocks the
        other. Two different county codes are two cases.

        Raises:
            InvalidCaseNumberError: ``case_number`` is not a case number.
            CaseAlreadyExistsError: That case exists, in this or its other
                form. The argument is the stored canonical number.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The case could not be persisted.
        """

    @abstractmethod
    def create_workspace(self, session: Session, name: str) -> Case:
        """Create a named collection, such as an attorney's searches.

        Requires no court case number. Stores a stripped, nonblank label with
        no control characters. ``case_number`` and initial settings.case_no
        are empty; no placeholder case number is generated. Duplicate names
        are compared exactly after stripping. Listed/resolved through cases()
        and get_case() alongside existing case workspaces.

        Raises:
            InvalidWorkspaceNameError: Blank name or a control character.
            WorkspaceAlreadyExistsError: The stripped name already exists.
            SessionExpiredError: The session is not valid, before other checks.
            StorageError: The workspace could not be persisted.
        """

    @abstractmethod
    def cases(self, session: Session) -> list[Case]:
        """Every case, in creation order.

        Raises:
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def get_case(self, session: Session, case_id: int) -> Case:
        """Resolve a case by id.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def settings(self, session: Session, case_id: int) -> CaseSettings:
        """The case's current settings.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def update_settings(self, session: Session, case_id: int, settings: CaseSettings) -> CaseSettings:
        """Replace the case's settings wholesale and return what was stored.
        Template variables are stored stripped of surrounding whitespace.

        Raises:
            CaseNotFoundError: No such case.
            InvalidSettingsError: A threshold is out of range.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The settings could not be persisted.
        """
