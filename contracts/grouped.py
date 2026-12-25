"""Contract: cluster and subgroup review of pending proposals.

A group is the pending, matched proposals one rule put in one subgroup. The
human looks at the group's anchors and extractor rates and decides all of it
or a chosen subset; every decision is still one promotion or rejection per
proposal through ``ProposalReview``, so the same checks and log entries apply.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from contracts.auth import Session
from contracts.errors import AppError
from contracts.proposals import PromotionOverrides
from contracts.rules import AnchorHit


@dataclass(frozen=True)
class ReviewGroup:
    """``anchors`` are those of the first proposal, as the representative
    excerpt. ``extractor_rates`` are ``(field, succeeded, tried)``."""

    cluster_id: str
    subgroup_key: str
    doc_type: str
    proposal_ids: tuple[str, ...]
    anchors: tuple[AnchorHit, ...]
    extractor_rates: tuple[tuple[str, int, int], ...]


@dataclass(frozen=True)
class GroupDecision:
    """``failed`` are ``(proposal_id, error class name)``; they stay as they
    were, and the others are kept."""

    done: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


class GroupReview(ABC):
    @abstractmethod
    def groups(self, session: Session, case_id: int) -> list[ReviewGroup]:
        """Groups of pending matched proposals, ordered by cluster and subgroup.

        Raises:
            CaseNotFoundError, SessionExpiredError, StorageError.
        """

    @abstractmethod
    def approve(
        self,
        session: Session,
        case_id: int,
        proposal_ids: Sequence[str],
        reviewer: str,
        notes: str = "",
        overrides: PromotionOverrides | None = None,
    ) -> GroupDecision:
        """Promote the listed proposals, applying the same corrections to each.

        Raises:
            CaseNotFoundError, SessionExpiredError, StorageError.
        """

    @abstractmethod
    def reject(
        self, session: Session, case_id: int, proposal_ids: Sequence[str], reviewer: str, reason: str
    ) -> GroupDecision:
        """Reject the listed proposals with one reason.

        Raises:
            CaseNotFoundError, SessionExpiredError, StorageError.
        """
