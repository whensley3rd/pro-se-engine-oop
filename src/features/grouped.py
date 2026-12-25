"""``contracts.GroupReview`` composed over ``ProposalReview``."""

from __future__ import annotations

from collections.abc import Sequence

from contracts import (
    GroupDecision,
    GroupReview,
    MatchStatus,
    PromotionOverrides,
    ProposalError,
    ProposalReview,
    ReviewGroup,
    Session,
    VocabularyError,
)

_EVERY_ROW = 1_000_000


class ProductionGroupReview(GroupReview):
    """Groups pending proposals and decides them one at a time through
    ``review``, which owns every write and check."""

    def __init__(self, review: ProposalReview) -> None:
        self._review = review

    def groups(self, session: Session, case_id: int) -> list[ReviewGroup]:
        grouped: dict[tuple[str, str], list] = {}
        for p in self._review.proposals(session, case_id, limit=_EVERY_ROW):
            if p.match_status is MatchStatus.MATCHED:
                grouped.setdefault((p.cluster_id, p.subgroup_key), []).append(p)
        result = []
        for (cluster, subgroup), members in sorted(grouped.items()):
            rates: dict[str, list[int]] = {}
            for p in members:
                for name, ok in p.extractor_success:
                    tally = rates.setdefault(name, [0, 0])
                    tally[0] += int(ok)
                    tally[1] += 1
            result.append(ReviewGroup(
                cluster, subgroup, members[0].doc_type,
                tuple(p.proposal_id for p in members), members[0].matched_anchors,
                tuple((name, ok, tried) for name, (ok, tried) in sorted(rates.items())),
            ))
        return result

    def approve(
        self,
        session: Session,
        case_id: int,
        proposal_ids: Sequence[str],
        reviewer: str,
        notes: str = "",
        overrides: PromotionOverrides | None = None,
    ) -> GroupDecision:
        return self._each(session, case_id, proposal_ids, lambda pid: self._review.promote(
            session, case_id, pid, reviewer, notes, overrides
        ))

    def reject(
        self, session: Session, case_id: int, proposal_ids: Sequence[str], reviewer: str, reason: str
    ) -> GroupDecision:
        return self._each(session, case_id, proposal_ids, lambda pid: self._review.reject(
            session, case_id, pid, reviewer, reason
        ))

    def _each(self, session: Session, case_id: int, proposal_ids: Sequence[str], decide) -> GroupDecision:
        self._review.proposals(session, case_id, limit=1)  # session and case, even for an empty list
        done, failed = [], []
        for pid in proposal_ids:
            try:
                decide(pid)
            except (ProposalError, VocabularyError) as exc:
                failed.append((pid, type(exc).__name__))
            else:
                done.append(pid)
        return GroupDecision(tuple(done), tuple(failed))
