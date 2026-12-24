"""Contract tests for ``ProposalReview``: the human-gated promotion step."""

from __future__ import annotations

import dataclasses
from datetime import date
from pathlib import Path

import pytest

from contracts import (
    UNKNOWN_PENDING_REVIEW,
    AppError,
    DocRecord,
    EventDateBasis,
    LogAction,
    MatchStatus,
    PromotionOverrides,
    Proposal,
    ProposalError,
    ProposalStateError,
    Resolution,
    ReviewStatus,
    RunStatus,
    SessionExpiredError,
    SourceContext,
    UnknownDocError,
    UnknownProposalError,
    VocabularyError,
)
from tests.catalog_helpers import FILLED, activate as _activate


@pytest.fixture
def reviewed(catalog, tmp_path: Path):
    """One MATCHED and one UNKNOWN proposal, run complete."""
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    (root / "match.txt").write_text("alpha beta\n", encoding="utf-8")
    (root / "unknown.txt").write_text("nothing\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    _activate(catalog, session, case.id)
    run = catalog.classifier.start(session, case.id)
    result = catalog.classifier.step(session, run.run_id)
    result = catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)
    assert result.run.status is RunStatus.COMPLETE
    rows = catalog.review.proposals(session, case.id)
    by_status = {r.match_status: r for r in rows}
    return catalog, session, case, by_status[MatchStatus.MATCHED], by_status[MatchStatus.UNKNOWN]


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (ProposalError, UnknownProposalError, ProposalStateError, UnknownDocError):
        assert issubclass(exc, AppError)


def test_proposal_row_matches_scanner_section_10():
    names = {f.name for f in dataclasses.fields(Proposal)}
    assert {
        "proposal_id", "file_id", "run_id", "match_status", "rule_id", "rule_version", "rule_status",
        "conflicting_rule_ids", "doc_type", "document_family", "proposed_fields", "extracted_fields",
        "extractor_success", "event_date", "event_date_basis", "privilege_class", "ocr_quality_status",
        "needs_reocr", "source_context", "matched_anchors", "possible_combined_pdf", "review_warnings",
        "cluster_id", "subgroup_key", "review_status", "reviewed_by", "reviewed_at", "review_notes",
        "promoted_to_doc_id",
    } <= names


def test_inventory_row_accommodates_deferred_phases():
    names = {f.name for f in dataclasses.fields(DocRecord)}
    assert {"parent_file_id", "page_range", "split_status", "content_hash", "document_family_id", "canonical"} <= names


# --------------------------------------------------------------------------- #
# listing
# --------------------------------------------------------------------------- #


def test_listing_filters_by_status_and_run(reviewed):
    catalog, session, case, matched, unknown = reviewed
    assert {r.proposal_id for r in catalog.review.proposals(session, case.id)} == {matched.proposal_id, unknown.proposal_id}
    assert all(r.review_status is ReviewStatus.PENDING for r in (matched, unknown))
    assert catalog.review.proposals(session, case.id, status=ReviewStatus.PROMOTED) == []
    assert catalog.review.proposals(session, case.id, run_id="nope") == []
    assert len(catalog.review.proposals(session, case.id, run_id=matched.run_id)) == 2
    assert catalog.review.get_proposal(session, case.id, matched.proposal_id) == matched
    with pytest.raises(UnknownProposalError):
        catalog.review.get_proposal(session, case.id, "P999999")
    assert unknown.doc_type == UNKNOWN_PENDING_REVIEW and matched.doc_type == catalog.doc_type.name
    assert matched.proposed_at.tzinfo is not None


# --------------------------------------------------------------------------- #
# promote / reject
# --------------------------------------------------------------------------- #


def test_promote_matched_proposal_writes_inventory_and_log(reviewed):
    catalog, session, case, matched, _ = reviewed
    assert catalog.review.inventory(session, case.id) == []
    doc = catalog.review.promote(session, case.id, matched.proposal_id, "alice", notes="looks right")
    assert isinstance(doc, DocRecord)
    assert doc.doc_type == matched.doc_type and doc.document_family == matched.document_family
    assert doc.parent_file_id == matched.file_id
    assert doc.promoted_from_proposal_id == matched.proposal_id
    assert doc.privilege_class is matched.privilege_class
    assert doc.last_modified.tzinfo is not None and doc.modified_by == "alice"
    assert catalog.review.inventory(session, case.id) == [doc]

    after = catalog.review.get_proposal(session, case.id, matched.proposal_id)
    assert after.review_status is ReviewStatus.PROMOTED
    assert after.promoted_to_doc_id == doc.doc_id
    assert after.reviewed_by == "alice" and after.review_notes == "looks right" and after.reviewed_at is not None
    assert catalog.review.proposals(session, case.id) == [p for p in catalog.review.proposals(session, case.id) if p.review_status is ReviewStatus.PENDING]

    log = catalog.review.decision_log(session, case.id, matched.proposal_id)
    assert any(e.action is LogAction.PROMOTE and e.actor == "alice" for e in log)
    with pytest.raises(ProposalStateError):
        catalog.review.promote(session, case.id, matched.proposal_id, "alice")


def test_unknown_proposal_needs_a_doc_type_override(reviewed):
    catalog, session, case, _, unknown = reviewed
    with pytest.raises(ProposalStateError):
        catalog.review.promote(session, case.id, unknown.proposal_id, "alice")
    with pytest.raises(VocabularyError):
        catalog.review.promote(
            session, case.id, unknown.proposal_id, "alice", overrides=PromotionOverrides(doc_type="not_a_type")
        )
    assert catalog.review.inventory(session, case.id) == []
    doc = catalog.review.promote(
        session, case.id, unknown.proposal_id, "alice", overrides=PromotionOverrides(doc_type=catalog.doc_type.name)
    )
    assert doc.doc_type == catalog.doc_type.name


def test_overrides_are_validated_against_vocabulary(reviewed):
    catalog, session, case, matched, _ = reviewed
    with pytest.raises(VocabularyError):
        catalog.review.promote(
            session, case.id, matched.proposal_id, "alice", overrides=PromotionOverrides(issue_tags=("made_up",))
        )
    with pytest.raises(VocabularyError):
        catalog.review.promote(
            session, case.id, matched.proposal_id, "alice", overrides=PromotionOverrides(custodian="nobody")
        )
    custodian = next(e.value for e in catalog.vocabulary.entries(session, case.id, "custodian") if not e.deprecated)
    issue_tag = next(e.value for e in catalog.vocabulary.entries(session, case.id, "issue_tag") if not e.deprecated)
    doc = catalog.review.promote(
        session, case.id, matched.proposal_id, "alice",
        overrides=PromotionOverrides(custodian=custodian, issue_tags=(issue_tag,)),
    )
    assert doc.custodian == custodian and doc.issue_tags == (issue_tag,)


def test_reject_marks_and_logs(reviewed):
    catalog, session, case, matched, _ = reviewed
    rejected = catalog.review.reject(session, case.id, matched.proposal_id, "alice", "wrong rule")
    assert rejected.review_status is ReviewStatus.REJECTED
    assert rejected.reviewed_by == "alice" and rejected.review_notes == "wrong rule"
    assert catalog.review.inventory(session, case.id) == []
    log = catalog.review.decision_log(session, case.id, matched.proposal_id)
    assert any(e.action is LogAction.DEMOTE and e.reason == "wrong rule" for e in log)
    with pytest.raises(ProposalStateError):
        catalog.review.reject(session, case.id, matched.proposal_id, "alice", "again")
    with pytest.raises(ProposalStateError):
        catalog.review.promote(session, case.id, matched.proposal_id, "alice")


def test_decision_log_is_append_only(reviewed):
    catalog, session, case, matched, unknown = reviewed
    before = catalog.review.decision_log(session, case.id)
    catalog.review.promote(session, case.id, matched.proposal_id, "alice")
    catalog.review.reject(session, case.id, unknown.proposal_id, "alice", "no")
    after = catalog.review.decision_log(session, case.id)
    assert after[: len(before)] == before
    assert len(after) >= len(before) + 2
    assert all(e.logged_at.tzinfo is not None for e in after)


def test_logged_out_session_rejected(reviewed):
    catalog, session, case, matched, _ = reviewed
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        catalog.review.proposals(session, case.id)
    with pytest.raises(SessionExpiredError):
        catalog.review.promote(session, case.id, matched.proposal_id, "alice")


def test_promotion_keeps_the_other_dates(reviewed):
    catalog, session, case, matched, _ = reviewed
    dated = [f for f in catalog.doc_type.fields if f.kind == "date" and f.name != catalog.doc_type.event_date_field]
    if not dated:
        pytest.skip("the harness doc-type declares a single date")
    doc = catalog.review.promote(
        session, case.id, matched.proposal_id, "alice",
        overrides=PromotionOverrides(fields=((dated[0].name, "2024-02-03"),)),
    )
    assert doc.secondary_dates == ((EventDateBasis.UNKNOWN, date(2024, 2, 3)),)
