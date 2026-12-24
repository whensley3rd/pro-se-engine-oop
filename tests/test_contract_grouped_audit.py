"""Contract tests for ``GroupReview`` and ``AuditSampler``."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from contracts import (
    AuditPhase,
    InvalidAuditError,
    ReviewStatus,
    SessionExpiredError,
    SourceContext,
)
from tests.catalog_helpers import FILLED, activate


def _proposed(catalog, tmp_path: Path):
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    (root / "one.txt").write_text("alpha beta\n", encoding="utf-8")
    (root / "two.txt").write_text("alpha beta again\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    activate(catalog, session, case.id)
    run = catalog.classifier.start(session, case.id)
    catalog.classifier.step(session, run.run_id)
    catalog.classifier.step(session, run.run_id)
    return session, case


def test_a_subset_of_a_group_is_decided(grouped_services, tmp_path: Path):
    catalog, grouped = grouped_services
    session, case = _proposed(catalog, tmp_path)
    (group,) = grouped.groups(session, case.id)
    assert len(group.proposal_ids) == 2 and group.anchors
    first, second = group.proposal_ids
    result = grouped.approve(session, case.id, [first, "P999999"], "alice")
    assert result.done == (first,) and result.failed == (("P999999", "UnknownProposalError"),)
    assert grouped.groups(session, case.id)[0].proposal_ids == (second,)
    assert grouped.reject(session, case.id, [second], "alice", "wrong").done == (second,)
    assert grouped.groups(session, case.id) == []
    assert catalog.review.get_proposal(session, case.id, second).review_status is ReviewStatus.REJECTED
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        grouped.approve(session, case.id, [], "alice")


def test_audit_sample_is_repeatable_and_saved(audit_services, tmp_path: Path):
    catalog, sampler = audit_services
    session, case = _proposed(catalog, tmp_path)
    first = sampler.sample(session, case.id, size=1, seed=7)
    assert [i.phase for i in first.items] == [AuditPhase.INTAKE, AuditPhase.PROPOSAL]
    assert sampler.sample(session, case.id, size=1, seed=7).items == first.items
    assert first.report_path == ""
    saved = sampler.sample(session, case.id, size=5, seed=7, dest_folder=str(tmp_path))
    with open(saved.report_path, encoding="utf-8-sig", newline="") as handle:
        assert len(list(csv.reader(handle))) == len(saved.items) + 1
    with pytest.raises(InvalidAuditError):
        sampler.sample(session, case.id, size=0)
    with pytest.raises(InvalidAuditError):
        sampler.sample(session, case.id, dest_folder=str(tmp_path / "missing"))
