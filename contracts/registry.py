"""Contract: the doc-type registry and the controlled vocabulary.

Layers 1 and 2 of the three-layer classification architecture
(``CATALOGING_RULES_DESIGN`` section 2): Vocabulary -> Doc-Type Registry ->
Rule Library. Both layers are *human-authored*. The classifier reads them;
it never creates, extends or edits an entry. The only writes exposed here are
explicit, logged human edits to the vocabulary.

A registry that fails validation does not load partially: ``doc_types``
raises ``RegistryLoadError`` naming every problem, and nothing classifies
until a human fixes the files.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

from contracts.auth import Session
from contracts.errors import AppError
from contracts.vocab import EventDateBasis, PrivilegeClass

#: Vocabulary dimensions (``CATALOGING_REVISION_SPEC`` section 4, ``Vocabulary``).
VOCABULARY_FIELDS: tuple[str, ...] = (
    "doc_type",
    "document_family",
    "party",
    "custodian",
    "source_context",
    "issue_tag",
    "privilege_class",
    "event_date_basis",
    "anchor_class",
    "match_mode",
    "medium",
)


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FieldSpec:
    """One field a doc-type declares. ``kind`` is the registry's declared
    kind (``string``, ``date``, ``enum``, ``party_ref``, ``money``, ...);
    ``enum_values`` is populated when ``kind == "enum"``."""

    name: str
    kind: str
    required: bool = False
    enum_values: tuple[str, ...] = ()
    privacy: str = ""


@dataclass(frozen=True)
class DocType:
    """One registry entry. ``high_risk`` marks types whose CONFLICT pauses
    immediately (SCANNER section 8)."""

    name: str
    family: str
    fields: tuple[FieldSpec, ...]
    minimum_anchor_classes: tuple[str, ...]
    event_date_field: str | None
    event_date_basis: EventDateBasis
    default_privilege_class: PrivilegeClass
    subgroup_axes: tuple[str, ...]
    high_risk: bool


@dataclass(frozen=True)
class VocabularyEntry:
    """One row of the ``Vocabulary`` sheet."""

    field_name: str
    value: str
    definition: str
    added_date: date | None
    deprecated: bool = False
    deprecated_date: date | None = None
    deprecated_reason: str = ""


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class RegistryError(AppError):
    """Base class for registry and vocabulary failures."""


class RegistryLoadError(RegistryError):
    """At least one registry entry failed validation. ``problems`` lists
    every one (machine text: ``<entry>: <what>``); nothing was loaded."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class UnknownDocTypeError(RegistryError):
    """No registry entry has that name."""


# --------------------------------------------------------------------------- #
# Interfaces
# --------------------------------------------------------------------------- #


class DocTypeRegistry(ABC):
    """Read-only view of the human-authored doc-type registry."""

    @abstractmethod
    def doc_types(self, session: Session) -> list[DocType]:
        """Every entry, sorted by name. All or nothing.

        Raises:
            RegistryLoadError: Any entry is invalid or references an unknown
                vocabulary value.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The registry could not be read.
        """

    @abstractmethod
    def get(self, session: Session, name: str) -> DocType:
        """Resolve one entry.

        Raises:
            UnknownDocTypeError: No such entry.
            RegistryLoadError: The registry is invalid.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The registry could not be read.
        """


class Vocabulary(ABC):
    """The case's controlled vocabulary. Values are added and deprecated by
    explicit human action only; nothing here is called by the classifier."""

    @abstractmethod
    def entries(self, session: Session, case_id: int, field_name: str | None = None) -> list[VocabularyEntry]:
        """Every entry, optionally for one dimension, including deprecated ones.

        Raises:
            VocabularyError: ``field_name`` is not one of ``VOCABULARY_FIELDS``.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The sheet could not be read.
        """

    @abstractmethod
    def is_allowed(self, session: Session, case_id: int, field_name: str, value: str) -> bool:
        """``True`` only for a known, non-deprecated value of ``field_name``.

        Raises:
            VocabularyError: ``field_name`` is not one of ``VOCABULARY_FIELDS``.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The sheet could not be read.
        """

    @abstractmethod
    def add_value(
        self, session: Session, case_id: int, field_name: str, value: str, definition: str, actor: str
    ) -> VocabularyEntry:
        """Add one value (dated today, logged).

        Raises:
            VocabularyError: Unknown ``field_name``, empty ``value``, or the
                value already exists (deprecated or not).
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The sheet could not be written.
        """

    @abstractmethod
    def deprecate(self, session: Session, case_id: int, field_name: str, value: str, reason: str, actor: str) -> VocabularyEntry:
        """Mark a value deprecated: still readable on old rows, rejected on
        new writes. Never deletes.

        Raises:
            VocabularyError: Unknown field or value, or already deprecated.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The sheet could not be written.
        """
