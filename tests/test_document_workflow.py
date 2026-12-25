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


# --------------------------------------------------------------------------- #
# Item 2: rules, pauses, incomplete settings, deferred files, duplicates, restart
# --------------------------------------------------------------------------- #

from contracts import (  # noqa: E402
    MissingTemplateVariablesError,
    Phase2Status,
    RuleDefinition,
    RuleStatus,
    RuleTerm,
)

#: One required term per anchor class of the shipped ``bank_statement`` type.
BANK_TEXT = (
    b"Example Credit Union\nStatement Period 01/01/2024 to 01/31/2024\nAccount Holder: Dana Defendant\n"
    + b"Ending balance and transaction detail follow for the period shown above. " * 8
    + b"\n"
)
BANK_RULE = RuleDefinition(
    rule_id="EXAMPLE_CU_STATEMENT",
    doc_type="bank_statement",
    required=(
        RuleTerm(text="Example Credit Union", anchor_class="institution_anchor"),
        RuleTerm(text="Statement Period", anchor_class="period_anchor"),
        RuleTerm(text="Account Holder:", anchor_class="holder_anchor"),
    ),
    fields=(("institution", "Example Credit Union"), ("holder", "defendant")),
)


def _ready_case(tmp_path: Path, services: Services | None = None):
    services = services or _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, CASE_NUMBER)
    services.cases.update_settings(session, case.id, FILLED)
    return services, session, case


def _source(tmp_path: Path, **files: bytes) -> Path:
    root = tmp_path / "originals"
    root.mkdir(exist_ok=True)
    for name, data in files.items():
        (root / name.replace("__", ".")).write_bytes(data)
    return root


def _normalize_and_intake(services: Services, session, case, source: Path):
    report = services.normalizer.normalize(session, case.id, str(source))
    services.intake.intake(session, case.id, report.normalized_root, SourceContext.LOCAL_DISK)
    return report


def test_human_authored_rule_matches_after_reload_and_backfills_the_skipped_file(tmp_path: Path):
    services, session, case = _ready_case(tmp_path)
    source = _source(tmp_path, statement__txt=BANK_TEXT)
    before = _sha(source / "statement.txt")
    _normalize_and_intake(services, session, case, source)

    run = services.classifier.start(session, case.id)
    paused = services.classifier.step(session, run.run_id)
    assert paused.run.status is RunStatus.PAUSED, "no rule yet, so the human is asked"

    authoring = services.rule_authoring
    draft = authoring.begin(session, case.id, run.run_id, BANK_RULE.rule_id, "bank_statement")
    authoring.edit(session, draft.draft_id, BANK_RULE)
    authored = authoring.confirm(session, draft.draft_id, "alice")
    assert authored.status is RuleStatus.DRAFT
    authoring.dry_run(session, draft.draft_id)
    active = authoring.activate(session, draft.draft_id, "alice")
    assert active.status is RuleStatus.ACTIVE
    assert services.classifier.pending_pause(session, run.run_id) == paused.pause, "still paused until Reload"

    result = services.classifier.resolve(session, run.run_id, Resolution.RELOAD)
    assert result.run.status is RunStatus.COMPLETE
    (proposal,) = [p for p in services.review.proposals(session, case.id) if p.match_status is MatchStatus.MATCHED]
    assert (proposal.rule_id, proposal.doc_type) == (BANK_RULE.rule_id, "bank_statement")

    doc = services.review.promote(session, case.id, proposal.proposal_id, "alice")
    assert doc.doc_type == "bank_statement"
    assert _sha(source / "statement.txt") == before, "source preserved"


def test_abort_then_resume_after_restart_returns_to_the_same_pause(tmp_path: Path):
    services, session, case = _ready_case(tmp_path)
    source = _source(tmp_path, memo__txt=UNKNOWN_TEXT)
    _normalize_and_intake(services, session, case, source)
    run = services.classifier.start(session, case.id)
    paused = services.classifier.step(session, run.run_id)
    assert paused.run.status is RunStatus.PAUSED
    aborted = services.classifier.resolve(session, run.run_id, Resolution.ABORT)
    assert aborted.run.status is RunStatus.ABORTED

    reopened = _production(tmp_path)
    again = reopened.authenticator.login("alice", "correct horse")
    resumed = reopened.classifier.resume(again, run.run_id)
    assert resumed.run.status is RunStatus.PAUSED
    assert resumed.pause == paused.pause
    assert reopened.classifier.resolve(again, run.run_id, Resolution.SKIP).run.status is RunStatus.COMPLETE


def test_incomplete_settings_block_a_run_until_every_variable_is_filled(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, CASE_NUMBER)
    partial = FILLED.__class__(**{**FILLED.__dict__, "judge_name": "  ", "defendant_firm": ""})
    services.cases.update_settings(session, case.id, partial)
    with pytest.raises(MissingTemplateVariablesError) as raised:
        services.classifier.start(session, case.id)
    assert set(raised.value.missing) == {"judge_name", "defendant_firm"}
    assert services.classifier.runs(session, case.id) == []

    services.cases.update_settings(session, case.id, FILLED)
    assert services.classifier.start(session, case.id).status in {RunStatus.RUNNING, RunStatus.COMPLETE}


def test_deferred_and_ocr_problem_files_are_recorded_but_not_classified(tmp_path: Path):
    services, session, case = _ready_case(tmp_path)
    notes = _source(tmp_path, notes__txt=b"too short")  # normalizes to a PDF below the empty-text threshold
    video = tmp_path / "video"
    video.mkdir()
    (video / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    _normalize_and_intake(services, session, case, notes)
    services.intake.intake(session, case.id, str(video), SourceContext.LOCAL_DISK)

    status = {r.original_filename: r.phase2_status for r in services.intake.files(session, case.id)}
    assert status["clip.mp4"] is Phase2Status.DEFERRED
    assert status["notes.pdf"] is Phase2Status.OCR_PROBLEM
    assert sorted((b.files_deferred, b.files_ocr_problem) for b in services.intake.batches(session, case.id)) == [
        (0, 1), (1, 0),
    ]

    run = services.classifier.start(session, case.id)
    result = services.classifier.step(session, run.run_id)
    assert result.run.status is RunStatus.COMPLETE
    assert [p.match_status for p in services.review.proposals(session, case.id)] == [MatchStatus.OCR_PROBLEM]
    assert services.review.inventory(session, case.id) == []
    assert (notes / "notes.txt").read_bytes() == b"too short"
    assert (video / "clip.mp4").is_file()


def test_duplicate_intake_adds_no_rows_and_duplicate_content_is_not_renormalized(tmp_path: Path):
    services, session, case = _ready_case(tmp_path)
    source = _source(tmp_path, a__txt=UNKNOWN_TEXT, copy_of_a__txt=UNKNOWN_TEXT)
    first = services.normalizer.normalize(session, case.id, str(source))
    assert first.files_skipped == 1, "identical content is normalized once"
    services.intake.intake(session, case.id, first.normalized_root, SourceContext.LOCAL_DISK)
    count = len(services.intake.files(session, case.id))
    again = services.intake.intake(session, case.id, first.normalized_root, SourceContext.LOCAL_DISK)
    assert again.files_new == 0
    assert len(services.intake.files(session, case.id)) == count == 1
    rerun = services.normalizer.normalize(session, case.id, str(source))
    assert rerun.files_converted == 0
    assert len(services.normalizer.manifest(session, case.id)) == 1


def test_results_survive_a_restart(tmp_path: Path):
    services, session, case = _ready_case(tmp_path)
    source = _source(tmp_path, memo__txt=UNKNOWN_TEXT)
    _normalize_and_intake(services, session, case, source)
    run = services.classifier.start(session, case.id)
    services.classifier.step(session, run.run_id)
    services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    (proposal,) = services.review.proposals(session, case.id)
    doc = services.review.promote(
        session, case.id, proposal.proposal_id, "alice", overrides=PromotionOverrides(doc_type="bank_statement"),
    )
    manifest = services.normalizer.manifest(session, case.id)
    records = services.intake.files(session, case.id)
    log = services.review.decision_log(session, case.id)

    reopened = _production(tmp_path)
    again = reopened.authenticator.login("alice", "correct horse")
    assert reopened.cases.settings(again, case.id) == FILLED
    assert reopened.normalizer.manifest(again, case.id) == manifest
    assert reopened.intake.files(again, case.id) == records
    assert reopened.review.inventory(again, case.id) == [doc]
    assert reopened.review.decision_log(again, case.id) == log
    assert _sha(source / "memo.txt") == hashlib.sha256(UNKNOWN_TEXT).hexdigest()


# --------------------------------------------------------------------------- #
# Item 3: hashes and case identity agree across services
# --------------------------------------------------------------------------- #

from contracts import UnknownFileError  # noqa: E402


def _text_pdf(path: Path, text: str) -> None:
    import fitz

    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(40, 40, 550, 780), text, fontsize=11)
        doc.save(path)


def test_text_pdf_keeps_one_hash_from_source_to_inventory(tmp_path: Path):
    services, session, case = _ready_case(tmp_path)
    source = tmp_path / "originals"
    source.mkdir()
    pdf = source / "already_text.pdf"
    _text_pdf(pdf, "A filed notice with a real text layer. " * 40)
    digest = _sha(pdf)

    report = services.normalizer.normalize(session, case.id, str(source))
    assert (report.files_copied, report.files_ocred, report.files_converted) == (1, 0, 0), "a text PDF is copied, not OCRed"
    (row,) = services.normalizer.manifest(session, case.id)
    assert row.source_sha256 == row.output_sha256 == digest

    services.intake.intake(session, case.id, report.normalized_root, SourceContext.LOCAL_DISK)
    (record,) = services.intake.files(session, case.id)
    assert record.sha256 == digest and record.case_id == case.id
    assert record.original_path == str(Path(row.output_path).resolve())

    run = services.classifier.start(session, case.id)
    services.classifier.step(session, run.run_id)
    services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    (proposal,) = services.review.proposals(session, case.id)
    assert proposal.file_id == record.file_id
    doc = services.review.promote(
        session, case.id, proposal.proposal_id, "alice", overrides=PromotionOverrides(doc_type="bank_statement"),
    )
    assert doc.content_hash == digest and doc.parent_file_id == record.file_id
    assert _sha(pdf) == digest, "source preserved"


def test_identical_files_in_two_cases_stay_in_their_own_case(tmp_path: Path):
    services, session, first = _ready_case(tmp_path)
    second = services.cases.create_case(session, "21CVD000001-590")
    services.cases.update_settings(session, second.id, FILLED)
    source = _source(tmp_path, memo__txt=UNKNOWN_TEXT)
    for case in (first, second):
        _normalize_and_intake(services, session, case, source)

    a, b = (services.intake.files(session, c.id)[0] for c in (first, second))
    assert a.sha256 == b.sha256, "same content, same hash"
    assert (a.case_id, b.case_id) == (first.id, second.id)
    assert a.file_id != b.file_id
    assert a.original_path != b.original_path, "each case normalizes into its own workspace folder"
    with pytest.raises(UnknownFileError):
        services.intake.get_file(session, second.id, a.file_id)

    for case in (first, second):
        run = services.classifier.start(session, case.id)
        services.classifier.step(session, run.run_id)
        services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    pa, pb = (services.review.proposals(session, c.id)[0] for c in (first, second))
    doc = services.review.promote(
        session, first.id, pa.proposal_id, "alice", overrides=PromotionOverrides(doc_type="bank_statement"),
    )
    assert services.review.inventory(session, first.id) == [doc]
    assert services.review.inventory(session, second.id) == []
    assert all(e.subject_id != pb.proposal_id for e in services.review.decision_log(session, first.id))


def test_archive_members_keep_their_hashes_through_to_intake(tmp_path: Path):
    import zipfile

    services, session, case = _ready_case(tmp_path)
    source = tmp_path / "originals"
    source.mkdir()
    archive = source / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("inside.txt", UNKNOWN_TEXT)
    archive_hash = _sha(archive)

    report = services.normalizer.normalize(session, case.id, str(source))
    assert report.archives_extracted == 1 and report.failed_sources == ()
    rows = services.normalizer.manifest(session, case.id)
    assert any(r.source_sha256 == archive_hash and r.output_path == "" for r in rows), "the archive itself has no output"
    member = next(r for r in rows if r.output_path)
    assert "bundle.zip" in member.notes

    services.intake.intake(session, case.id, report.normalized_root, SourceContext.LOCAL_DISK)
    (record,) = services.intake.files(session, case.id)
    assert record.sha256 == member.output_sha256
    assert _sha(archive) == archive_hash, "source preserved"


def test_image_input_needs_tesseract_and_nothing_is_written_without_it(tmp_path: Path):
    """Tesseract is not installed on the development machine; where it is
    missing this asserts the explicit, side-effect-free failure rather than
    pretending OCR ran. Where it is installed the OCR path has its own tests
    (``tests/test_normalize_production.py``)."""
    from PIL import Image

    from contracts import ToolUnavailableError
    from src.features import normalize as normalize_module

    if normalize_module._find_tessdata() is not None:
        pytest.skip("Tesseract is installed; OCR is exercised in test_normalize_production")
    services, session, case = _ready_case(tmp_path)
    source = tmp_path / "originals"
    source.mkdir()
    Image.new("RGB", (200, 80), "white").save(source / "scan.png")
    with pytest.raises(ToolUnavailableError):
        services.normalizer.normalize(session, case.id, str(source))
    assert services.normalizer.manifest(session, case.id) == []
    assert (source / "scan.png").is_file()
