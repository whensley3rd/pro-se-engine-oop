"""Contract tests for ``Classifier``.

The legacy ``test_classifier_run.py`` is the spec in test form; these
mirror it against the ABC.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from contracts import (
    UNKNOWN_PENDING_REVIEW,
    AppError,
    Classifier,
    ClassifierError,
    ClassifierRun,
    MatchStatus,
    MissingTemplateVariablesError,
    PausePayload,
    PauseReason,
    Phase2Status,
    Resolution,
    RunStartError,
    RunStateError,
    RunStatus,
    SessionExpiredError,
    SourceContext,
    StepResult,
    UnknownRunError,
)
from tests.catalog_helpers import FILLED, activate as _activate


@pytest.fixture
def logged_in(catalog, tmp_path: Path):
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    (root / "f1.txt").write_text("alpha beta gamma\n", encoding="utf-8")
    (root / "f2.txt").write_text("nothing relevant here\n", encoding="utf-8")
    (root / "f3.txt").write_text("alpha beta again\n", encoding="utf-8")
    (root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    files = {r.original_filename: r for r in catalog.intake.files(session, case.id)}
    assert files["photo.png"].phase2_status is Phase2Status.DEFERRED
    return catalog, session, case, files


# --------------------------------------------------------------------------- #
# Implementation-free: structure encodes the runtime contract
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (ClassifierError, RunStartError, MissingTemplateVariablesError, UnknownRunError, RunStateError):
        assert issubclass(exc, AppError)
    assert MissingTemplateVariablesError(("judge_name",)).missing == ("judge_name",)
    assert issubclass(MissingTemplateVariablesError, RunStartError)


def test_classifier_has_no_path_to_the_inventory():
    names = {n for n in dir(Classifier) if not n.startswith("_")}
    assert names == {"start", "step", "pending_pause", "resolve", "resume", "runs", "pause"}
    assert not any("promot" in n or "inventory" in n for n in names)


def test_pause_payload_carries_the_seven_items_in_order():
    names = [f.name for f in dataclasses.fields(PausePayload)]
    order = ["file_id", "original_filename", "medium", "ocr_char_count", "text_pages", "diagnostics", "hints", "reason"]
    assert [n for n in names if n in order] == order


def test_resolutions_are_skip_reload_abort():
    assert {r.value for r in Resolution} == {"skip", "reload", "abort"}


# --------------------------------------------------------------------------- #
# start checklist
# --------------------------------------------------------------------------- #


def test_empty_template_variable_is_a_hard_stop_before_any_file_is_read(logged_in):
    catalog, session, case, _ = logged_in
    catalog.cases.update_settings(session, case.id, dataclasses.replace(FILLED, judge_name=""))
    with pytest.raises(MissingTemplateVariablesError) as info:
        catalog.classifier.start(session, case.id)
    assert info.value.missing == ("judge_name",)
    assert catalog.classifier.runs(session, case.id) == []
    assert catalog.review.proposals(session, case.id, status=None) == []


def test_start_counts_only_queued_files(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    assert isinstance(run, ClassifierRun)
    assert (run.status, run.processed, run.total) == (RunStatus.RUNNING, 0, 3)
    assert run.started_at.tzinfo is not None and run.finished_at is None
    assert catalog.classifier.runs(session, case.id) == [run]


# --------------------------------------------------------------------------- #
# pause / resolve
# --------------------------------------------------------------------------- #


def test_zero_rules_pauses_on_the_first_file(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    result = catalog.classifier.step(session, run.run_id)
    assert isinstance(result, StepResult)
    assert result.run.status is RunStatus.PAUSED and result.pause is not None
    p = result.pause
    assert p.file_id == files["f1.txt"].file_id
    assert p.original_filename == "f1.txt"
    assert p.reason is PauseReason.NO_RULE_MATCHED
    assert (p.position, p.total, p.active_rule_count) == (1, 3, 0)
    assert p.diagnostics == () and p.conflicting_rule_ids == () and p.missing_fields == ()
    assert p.text_pages and "alpha" in p.text_pages[0]
    assert result.run.paused_at_file_id == p.file_id
    with pytest.raises(RunStateError):
        catalog.classifier.step(session, run.run_id)


def test_skip_every_unknown_records_unknown_pending_review_only(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    result = catalog.classifier.step(session, run.run_id)
    seen = [result.pause.file_id]
    while result.run.status is RunStatus.PAUSED:
        result = catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)
        if result.pause:
            seen.append(result.pause.file_id)
    assert result.run.status is RunStatus.COMPLETE and result.pause is None
    assert result.run.finished_at is not None
    assert seen == [files[n].file_id for n in ("f1.txt", "f2.txt", "f3.txt")]
    rows = catalog.review.proposals(session, case.id, status=None)
    assert len(rows) == 3
    assert all(r.match_status is MatchStatus.UNKNOWN and r.doc_type == UNKNOWN_PENDING_REVIEW for r in rows)
    assert all(r.run_id == run.run_id and r.rule_id is None for r in rows)
    assert dict(result.run.counts).get(MatchStatus.UNKNOWN) == 3
    with pytest.raises(RunStateError):
        catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)


def test_pending_pause_is_read_only_and_tracks_the_current_file(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    first = catalog.classifier.step(session, run.run_id)
    proposals = catalog.review.proposals(session, case.id, status=None)
    for _ in range(2):
        assert catalog.classifier.pending_pause(session, run.run_id) == first.pause
        assert catalog.classifier.pause(session, run.run_id) == first.pause
    assert catalog.classifier.runs(session, case.id) == [first.run]
    assert catalog.review.proposals(session, case.id, status=None) == proposals
    following = catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)
    assert catalog.classifier.pending_pause(session, run.run_id) == following.pause
    assert catalog.classifier.pause(session, run.run_id) == following.pause
    assert following.pause.file_id == files["f2.txt"].file_id


@pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.COMPLETE, RunStatus.ABORTED])
def test_pending_pause_rejects_non_paused_runs(logged_in, status):
    catalog, session, case, _ = logged_in
    run = catalog.classifier.start(session, case.id)
    if status is not RunStatus.RUNNING:
        result = catalog.classifier.step(session, run.run_id)
        resolution = Resolution.ABORT if status is RunStatus.ABORTED else Resolution.SKIP
        while result.run.status is RunStatus.PAUSED:
            result = catalog.classifier.resolve(session, run.run_id, resolution)
        assert result.run.status is status
    with pytest.raises(RunStateError):
        catalog.classifier.pending_pause(session, run.run_id)


def test_matched_files_do_not_pause(logged_in):
    catalog, session, case, files = logged_in
    _activate(catalog, session, case.id)
    run = catalog.classifier.start(session, case.id)
    result = catalog.classifier.step(session, run.run_id)
    assert result.pause is not None and result.pause.file_id == files["f2.txt"].file_id
    assert result.pause.active_rule_count == 1
    (diag,) = result.pause.diagnostics
    assert diag.rule_id == "ALPHA_BETA" and diag.missing_terms
    result = catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)
    assert result.run.status is RunStatus.COMPLETE
    by_file = {r.file_id: r for r in catalog.review.proposals(session, case.id, status=None)}
    assert by_file[files["f1.txt"].file_id].match_status is MatchStatus.MATCHED
    assert by_file[files["f1.txt"].file_id].doc_type == catalog.doc_type.name
    assert by_file[files["f1.txt"].file_id].rule_id == "ALPHA_BETA"
    assert by_file[files["f1.txt"].file_id].matched_anchors
    assert by_file[files["f2.txt"].file_id].match_status is MatchStatus.UNKNOWN
    assert by_file[files["f3.txt"].file_id].match_status is MatchStatus.MATCHED


def test_reload_after_adding_a_rule_matches_current_file_and_backfills(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    catalog.classifier.step(session, run.run_id)  # paused at f1
    result = catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)  # f1 unknown, paused at f2
    assert result.pause.file_id == files["f2.txt"].file_id
    _activate(catalog, session, case.id)
    result = catalog.classifier.resolve(session, run.run_id, Resolution.RELOAD)
    assert result.pause is not None and result.pause.file_id == files["f2.txt"].file_id, "f2 still unknown"
    assert result.pause.active_rule_count == 1
    result = catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)
    assert result.run.status is RunStatus.COMPLETE

    f1_rows = [r for r in catalog.review.proposals(session, case.id, status=None) if r.file_id == files["f1.txt"].file_id]
    assert [r.match_status for r in f1_rows] == [MatchStatus.UNKNOWN, MatchStatus.MATCHED], "backfill is append-only"
    log = catalog.review.decision_log(session, case.id, files["f1.txt"].file_id)
    assert log, "backfill is logged"


def test_failed_reload_changes_nothing_and_pauses_again(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    before = catalog.classifier.step(session, run.run_id)
    catalog.cases.update_settings(session, case.id, dataclasses.replace(FILLED, judge_name=""))
    with pytest.raises(RunStartError):
        catalog.classifier.resolve(session, run.run_id, Resolution.RELOAD)
    (run_now,) = catalog.classifier.runs(session, case.id)
    assert run_now.status is RunStatus.PAUSED and run_now.paused_at_file_id == before.pause.file_id
    assert len(catalog.review.proposals(session, case.id, status=None)) == 0


def test_abort_then_resume_pauses_again_on_the_same_file(logged_in):
    catalog, session, case, files = logged_in
    run = catalog.classifier.start(session, case.id)
    catalog.classifier.step(session, run.run_id)
    catalog.classifier.resolve(session, run.run_id, Resolution.SKIP)  # f1 resolved, paused at f2
    aborted = catalog.classifier.resolve(session, run.run_id, Resolution.ABORT)
    assert aborted.run.status is RunStatus.ABORTED and aborted.pause is None
    assert aborted.run.paused_at_file_id == files["f2.txt"].file_id
    with pytest.raises(RunStateError):
        catalog.classifier.step(session, run.run_id)
    resumed = catalog.classifier.resume(session, run.run_id)
    assert resumed.run.status is RunStatus.PAUSED
    assert resumed.pause.file_id == files["f2.txt"].file_id, "resumes at the aborted file"
    assert len([r for r in catalog.review.proposals(session, case.id, status=None) if r.file_id == files["f1.txt"].file_id]) == 1
    with pytest.raises(RunStateError):
        catalog.classifier.resume(session, run.run_id)


def test_unknown_run_rejected(logged_in):
    catalog, session, case, _ = logged_in
    for call in (
        lambda: catalog.classifier.step(session, "nope"),
        lambda: catalog.classifier.pending_pause(session, "nope"),
        lambda: catalog.classifier.resolve(session, "nope", Resolution.SKIP),
        lambda: catalog.classifier.resume(session, "nope"),
    ):
        with pytest.raises(UnknownRunError):
            call()


def test_logged_out_session_rejected(logged_in):
    catalog, session, case, _ = logged_in
    run = catalog.classifier.start(session, case.id)
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        catalog.classifier.pending_pause(session, run.run_id)
    with pytest.raises(SessionExpiredError):
        catalog.classifier.pending_pause(session, "nope")
    with pytest.raises(SessionExpiredError):
        catalog.classifier.step(session, run.run_id)
    with pytest.raises(SessionExpiredError):
        catalog.classifier.runs(session, case.id)
