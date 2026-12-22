"""Document workflow through the production builder (issue #9).

Every test builds the real services with ``build_production`` over a temp
directory (isolated database, workspace and sources) and drives them in the
order an operator would. Source files are never modified.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from contracts import (
    TEMPLATE_VARIABLES,
    LogAction,
    MatchStatus,
    PromotionOverrides,
    ReviewStatus,
    Resolution,
    RunStatus,
    SourceContext,
)
from src.container import Services, build_production
from tests.catalog_helpers import FILLED

CASE_NUMBER = "20CVD006144-590"
# Long enough to clear the default OCR text thresholds (500 chars), so intake marks them ready.
UNKNOWN_TEXT = (b"A memorandum nobody has written a rule for. " * 20) + b"\n"
SECOND_TEXT = (b"A second unfamiliar notice awaiting a person. " * 20) + b"\n"


def _production(tmp_path: Path) -> Services:
    return build_production(
        tmp_path / "app.db",
        workspace_root=tmp_path / "workspace",
        cdp_url="http://127.0.0.1:9",
        token_path=tmp_path / "gmail_token.json",
    )


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_register_to_inventory_and_decision_history(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, CASE_NUMBER)

    # All eight template variables are required before a run may start.
    assert len(TEMPLATE_VARIABLES) == 8
    services.cases.update_settings(session, case.id, FILLED)
    saved = services.cases.settings(session, case.id)
    assert saved.missing_template_variables() == ()
    assert set(saved.template_variables()) == set(TEMPLATE_VARIABLES)

    source = tmp_path / "originals"
    source.mkdir()
    first, second = source / "first.txt", source / "second.txt"
    first.write_bytes(UNKNOWN_TEXT)
    second.write_bytes(SECOND_TEXT)
    original_hashes = {p.name: _sha(p) for p in (first, second)}

    report = services.normalizer.normalize(session, case.id, str(source))
    assert report.failed_sources == ()
    assert report.files_converted == 2
    manifest = services.normalizer.manifest(session, case.id)
    assert len(manifest) == 2
    assert {Path(r.source_path).name: r.source_sha256 for r in manifest} == original_hashes
    assert all(Path(r.output_path).is_file() for r in manifest)

    batch = services.intake.intake(session, case.id, report.normalized_root, SourceContext.LOCAL_DISK)
    assert batch.files_new == 2
    records = services.intake.files(session, case.id)
    assert {r.sha256 for r in records} == {r.output_sha256 for r in manifest}

    run = services.classifier.start(session, case.id)
    result = services.classifier.step(session, run.run_id)
    assert result.run.status is RunStatus.PAUSED
    result = services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    while result.run.status is RunStatus.PAUSED:
        result = services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    assert result.run.status is RunStatus.COMPLETE
    assert services.review.inventory(session, case.id) == [], "nothing is inventoried before a human decides"

    proposals = services.review.proposals(session, case.id)
    assert len(proposals) == 2
    assert {p.match_status for p in proposals} == {MatchStatus.UNKNOWN}
    keep, drop = proposals

    doc = services.review.promote(
        session, case.id, keep.proposal_id, "alice", notes="reviewed",
        overrides=PromotionOverrides(doc_type="bank_statement"),
    )
    rejected = services.review.reject(session, case.id, drop.proposal_id, "alice", "not a case document")
    assert rejected.review_status is ReviewStatus.REJECTED

    assert services.review.inventory(session, case.id) == [doc]
    assert doc.promoted_from_proposal_id == keep.proposal_id
    assert doc.parent_file_id == keep.file_id
    assert doc.content_hash == services.intake.get_file(session, case.id, keep.file_id).sha256

    log = services.review.decision_log(session, case.id)
    assert sum(e.action is LogAction.PROMOTE for e in log) == 1
    assert any(e.action is LogAction.DEMOTE and e.reason == "not a case document" for e in log)

    for path, digest in original_hashes.items():
        assert _sha(source / path) == digest, "source files are preserved"
