"""Contract: proposal review, promotion to the inventory, and the decision log.

The classifier writes ``Doc_Proposals`` only. Promotion to ``Doc_Inventory``
is a separate, human-gated action and this ABC is the *only* interface that
performs it (``CATALOGING_REVISION_SPEC`` sections 2.12 and 5.8). Every
promotion, rejection and later change is appended to ``Decision_Log``;
nothing is ever deleted or silently overwritten.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime

from contracts.auth import Session
from contracts.errors import AppError
from contracts.rules import AnchorHit
from contracts.vocab import (
    EventDateBasis,
    LogAction,
    MatchStatus,
    OcrQualityStatus,
    PrivilegeClass,
    ReviewStatus,
    RuleStatus,
    SourceContext,
)


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Proposal:
    """One ``Doc_Proposals`` row (SCANNER section 10). ``doc_type`` is
    ``unknown_pending_review`` unless ``match_status is MATCHED``.
    Field maps are tuples of ``(name, value)`` pairs."""

    proposal_id: str
    file_id: str
    run_id: str
    proposed_at: datetime
    match_status: MatchStatus
    rule_id: str | None
    rule_version: int | None
    rule_status: RuleStatus | None
    conflicting_rule_ids: tuple[str, ...]
    doc_type: str
    document_family: str
    proposed_fields: tuple[tuple[str, str], ...]
    extracted_fields: tuple[tuple[str, str], ...]
    extractor_success: tuple[tuple[str, bool], ...]
    event_date: date | None
    event_date_basis: EventDateBasis
    privilege_class: PrivilegeClass
    ocr_quality_status: OcrQualityStatus
    needs_reocr: bool
    source_context: SourceContext
    matched_anchors: tuple[AnchorHit, ...]
    possible_combined_pdf: bool
    review_warnings: tuple[str, ...]
    cluster_id: str
    subgroup_key: str
    review_status: ReviewStatus
    reviewed_by: str = ""
    reviewed_at: datetime | None = None
    review_notes: str = ""
    promoted_to_doc_id: str | None = None


@dataclass(frozen=True)
class DocRecord:
    """One ``Doc_Inventory`` row: post-promotion truth."""

    doc_id: str
    parent_file_id: str
    parent_doc_id: str | None
    page_range: str
    split_status: str
    doc_type: str
    document_family: str
    event_date: date | None
    event_date_basis: EventDateBasis
    secondary_dates: tuple[tuple[EventDateBasis, date], ...]
    custodian: str
    fields: tuple[tuple[str, str], ...]
    content_hash: str
    document_family_id: str
    canonical: bool
    privilege_class: PrivilegeClass
    issue_tags: tuple[str, ...]
    excerpt_of_doc_id: str | None
    status: str
    last_modified: datetime
    modified_by: str
    promoted_from_proposal_id: str


@dataclass(frozen=True)
class DecisionLogEntry:
    """One append-only ``Decision_Log`` row. ``subject_id`` is a doc, file or
    proposal id. Privileged content is never logged, only ids and classes."""

    log_id: str
    logged_at: datetime
    subject_id: str
    action: LogAction
    from_value: str
    to_value: str
    reason: str
    actor: str
    rule_id: str = ""
    rule_version: int | None = None


@dataclass(frozen=True)
class PromotionOverrides:
    """Human corrections applied at promotion. ``doc_type`` is required when
    the proposal is not ``MATCHED``. ``fields`` replace the proposed values
    for the named fields only."""

    doc_type: str | None = None
    fields: tuple[tuple[str, str], ...] = ()
    custodian: str = ""
    issue_tags: tuple[str, ...] = ()
    privilege_class: PrivilegeClass | None = None


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class ProposalError(AppError):
    """Base class for review failures."""


class UnknownProposalError(ProposalError):
    """No proposal has that id in this case."""


class ProposalStateError(ProposalError):
    """The proposal is not ``PENDING`` (already promoted or rejected), or it
    is not ``MATCHED`` and no ``doc_type`` override was given."""


class UnknownDocError(ProposalError):
    """No inventory row has that ``doc_id`` in this case."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class ProposalReview(ABC):
    """Lists proposals, promotes or rejects them, and reads the inventory and log."""

    @abstractmethod
    def proposals(
        self,
        session: Session,
        case_id: int,
        status: ReviewStatus | None = ReviewStatus.PENDING,
        run_id: str | None = None,
        limit: int = 200,
    ) -> list[Proposal]:
        """Proposals for the case, oldest first, filtered by review status
        (``None`` for all) and optionally by run.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def get_proposal(self, session: Session, case_id: int, proposal_id: str) -> Proposal:
        """Resolve one proposal.

        Raises:
            UnknownProposalError: No such proposal.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def promote(
        self,
        session: Session,
        case_id: int,
        proposal_id: str,
        reviewer: str,
        notes: str = "",
        overrides: PromotionOverrides | None = None,
    ) -> DocRecord:
        """Write one inventory row from a pending proposal, mark the proposal
        ``PROMOTED`` with ``promoted_to_doc_id`` set, and log ``PROMOTE``.
        Every category value is validated against the vocabulary.

        Raises:
            ProposalStateError: Not pending, or unmatched without a ``doc_type`` override.
            VocabularyError: A category value is not allowed.
            UnknownProposalError: No such proposal.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The inventory could not be written.
        """

    @abstractmethod
    def reject(self, session: Session, case_id: int, proposal_id: str, reviewer: str, reason: str) -> Proposal:
        """Mark a pending proposal ``REJECTED`` and log ``DEMOTE`` with the reason.

        Raises:
            ProposalStateError: Not pending.
            UnknownProposalError: No such proposal.
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be written.
        """

    @abstractmethod
    def inventory(self, session: Session, case_id: int, limit: int = 200) -> list[DocRecord]:
        """Inventory rows for the case, oldest ``doc_id`` first.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def decision_log(self, session: Session, case_id: int, subject_id: str | None = None) -> list[DecisionLogEntry]:
        """Log entries in the order written, optionally for one subject id.

        Raises:
            CaseNotFoundError: No such case.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """
