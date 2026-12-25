"""Contract tests for ``FileIntake``. Run against every implementation.

These encode the Phase 1 hard rules as assertions: content-blind rows,
stable ids, idempotent re-runs, immutable originals, routing by medium.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import pytest

from contracts import (
    MAIL_ORIGINALS_FOLDER,
    INTAKE_PHASE_HASH,
    INTAKE_PHASE_OCR_GATE,
    INTAKE_PHASE_WALK,
    PASS_THROUGH_EXTENSIONS,
    AppError,
    CaseNotFoundError,
    FileRecord,
    IntakeAbortedError,
    IntakeBatch,
    IntakeError,
    Medium,
    OcrQualityStatus,
    Phase2Status,
    Progress,
    RootNotFoundError,
    SessionExpiredError,
    SourceContext,
    UnknownFileError,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n2 0 obj << /Type /Font >> endobj\n%%EOF\n"
TREE: dict[str, bytes] = {
    "a.txt": b"hello world\n",
    "sub/b.pdf": PDF_BYTES,
    "c.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
}


@pytest.fixture
def logged_in(intake_services):
    auth, cases, intake = intake_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    return auth, cases, intake, session, case


@pytest.fixture
def originals(tmp_path: Path) -> Path:
    root = tmp_path / "originals"
    for rel, data in TREE.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def _snapshot(root: Path) -> dict[Path, tuple[int, int, str]]:
    out = {}
    for p in root.rglob("*"):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(root)] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def _by_name(rows: list[FileRecord]) -> dict[str, FileRecord]:
    return {r.original_filename: r for r in rows}


# --------------------------------------------------------------------------- #
# Implementation-free: the contract's own invariants (Lesson L14 as code)
# --------------------------------------------------------------------------- #


def test_phase1_rows_are_content_blind():
    names = {f.name for f in dataclasses.fields(FileRecord)}
    for forbidden in ("doc_type", "event_date", "party", "proposed_doc_type", "confidence", "document_family"):
        assert forbidden not in names, f"FileRecord must not carry {forbidden}: Phase 1 is content-blind"


def test_file_record_mirrors_file_inventory_columns():
    names = {f.name for f in dataclasses.fields(FileRecord)}
    assert {
        "file_id", "sha256", "intake_date", "original_path", "original_filename", "medium", "mime_type",
        "byte_size", "pages", "ocr_quality_status", "ocr_char_count_first5pages", "ocr_chars_per_page_avg",
        "needs_reocr", "source_context", "batch_id", "last_seen", "phase2_status", "notes",
    } <= names


def test_exceptions_are_app_errors():
    for exc in (IntakeError, RootNotFoundError, UnknownFileError, IntakeAbortedError):
        assert issubclass(exc, AppError)


def test_dataclasses_are_frozen_and_hashable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        Progress("walk", 0).done = 1  # type: ignore[misc]
    assert hash(Progress("walk", 0)) == hash(Progress("walk", 0))


def test_medium_values_are_the_decided_vocabulary():
    assert {m.value for m in Medium} == {
        "pdf_text", "pdf_scanned", "text_doc", "image", "video", "audio", "native_export", "unknown",
    }


# --------------------------------------------------------------------------- #
# intake()
# --------------------------------------------------------------------------- #


def test_intake_records_every_file(logged_in, originals):
    _, _, intake, session, case = logged_in
    batch = intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    assert isinstance(batch, IntakeBatch)
    assert (batch.files_seen, batch.files_new, batch.files_updated) == (3, 3, 0)
    assert batch.case_id == case.id
    assert batch.source_context is SourceContext.LOCAL_DISK
    assert batch.started_at.tzinfo is not None and batch.finished_at.tzinfo is not None
    assert batch.finished_at >= batch.started_at

    rows = intake.files(session, case.id)
    assert len(rows) == 3
    by_name = _by_name(rows)
    for rel, data in TREE.items():
        r = by_name[Path(rel).name]
        assert r.sha256 == hashlib.sha256(data).hexdigest()
        assert r.byte_size == len(data)
        assert Path(r.original_path).resolve() == (originals / rel).resolve()
        assert Path(r.original_path).is_absolute()
        assert r.case_id == case.id
        assert r.batch_id == batch.batch_id
        assert r.source_context is SourceContext.LOCAL_DISK
        assert r.intake_date.tzinfo is not None and r.last_seen.tzinfo is not None
        assert r.file_id
    assert len({r.file_id for r in rows}) == 3, "file ids are unique"


def test_medium_detected_from_extension_and_magic(logged_in, originals):
    _, _, intake, session, case = logged_in
    intake.intake(session, case.id, str(originals), SourceContext.SCANNER)
    by_name = _by_name(intake.files(session, case.id))
    assert by_name["a.txt"].medium is Medium.TEXT_DOC
    assert by_name["c.png"].medium is Medium.IMAGE
    assert by_name["b.pdf"].medium in (Medium.PDF_TEXT, Medium.PDF_SCANNED)


def test_office_and_mail_files_are_queued_text_documents(logged_in, tmp_path):
    _, _, intake, session, case = logged_in
    root = tmp_path / "office"
    root.mkdir()
    for ext in PASS_THROUGH_EXTENSIONS:
        (root / f"file{ext}").write_bytes(f"stand-in {ext}".encode())
    intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    rows = intake.files(session, case.id)
    assert sorted(Path(r.original_filename).suffix for r in rows) == sorted(PASS_THROUGH_EXTENSIONS)
    for r in rows:
        assert r.medium is Medium.TEXT_DOC
        assert r.phase2_status is Phase2Status.QUEUED


def test_routing_by_medium(logged_in, originals):
    _, _, intake, session, case = logged_in
    batch = intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    by_name = _by_name(intake.files(session, case.id))
    assert by_name["a.txt"].phase2_status is Phase2Status.QUEUED
    assert by_name["c.png"].phase2_status is Phase2Status.DEFERRED
    assert by_name["b.pdf"].phase2_status in (Phase2Status.QUEUED, Phase2Status.OCR_PROBLEM)
    assert batch.files_deferred == 1
    assert batch.files_ocr_problem == sum(1 for r in by_name.values() if r.phase2_status is Phase2Status.OCR_PROBLEM)


def test_ocr_fields_consistent(logged_in, originals):
    _, _, intake, session, case = logged_in
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    for r in intake.files(session, case.id):
        if r.ocr_char_count_first5pages is None:
            assert r.ocr_quality_status is OcrQualityStatus.NEEDS_REVIEW
            assert r.ocr_chars_per_page_avg is None
        else:
            assert r.ocr_char_count_first5pages >= 0
        if r.phase2_status is Phase2Status.OCR_PROBLEM:
            assert r.ocr_quality_status in (OcrQualityStatus.EMPTY_TEXT, OcrQualityStatus.OCR_ERROR)


def test_rerun_is_idempotent(logged_in, originals):
    _, _, intake, session, case = logged_in
    first = intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    before = {r.file_id: r for r in intake.files(session, case.id)}
    second = intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    assert second.batch_id != first.batch_id
    assert (second.files_seen, second.files_new, second.files_updated) == (3, 0, 3)
    after = {r.file_id: r for r in intake.files(session, case.id)}
    assert after.keys() == before.keys(), "no new rows, same ids"
    for fid, r in after.items():
        assert r.last_seen >= before[fid].last_seen
        assert r.intake_date == before[fid].intake_date
        assert r.batch_id == first.batch_id, "batch_id records where the file was first seen"
    assert [b.batch_id for b in intake.batches(session, case.id)] == [second.batch_id, first.batch_id]


def test_new_file_between_runs_is_added_without_renumbering(logged_in, originals):
    _, _, intake, session, case = logged_in
    first = intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    old_ids = {r.file_id for r in intake.files(session, case.id)}
    (originals / "d.txt").write_bytes(b"late arrival\n")
    second = intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    assert (second.files_seen, second.files_new, second.files_updated) == (4, 1, 3)
    rows = intake.files(session, case.id)
    assert old_ids < {r.file_id for r in rows}
    assert [r.original_filename for r in intake.files(session, case.id, batch_id=second.batch_id)] == ["d.txt"]
    assert len(intake.files(session, case.id, batch_id=first.batch_id)) == 3


def test_identical_content_at_two_paths_is_two_rows_one_hash(logged_in, originals):
    _, _, intake, session, case = logged_in
    (originals / "sub" / "a-copy.txt").write_bytes(TREE["a.txt"])
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    by_name = _by_name(intake.files(session, case.id))
    assert by_name["a.txt"].sha256 == by_name["a-copy.txt"].sha256
    assert by_name["a.txt"].file_id != by_name["a-copy.txt"].file_id


def test_originals_are_untouched(logged_in, originals):
    _, _, intake, session, case = logged_in
    before = _snapshot(originals)
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    assert _snapshot(originals) == before, "intake must never write inside the originals tree"


def test_files_are_ordered_by_file_id_and_limited(logged_in, originals):
    _, _, intake, session, case = logged_in
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    rows = intake.files(session, case.id)
    assert [r.file_id for r in rows] == sorted(r.file_id for r in rows)
    assert intake.files(session, case.id, limit=2) == rows[:2]


def test_get_file_round_trips_and_unknown_rejected(logged_in, originals):
    _, _, intake, session, case = logged_in
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    (row,) = intake.files(session, case.id, limit=1)
    assert intake.get_file(session, case.id, row.file_id) == row
    with pytest.raises(UnknownFileError):
        intake.get_file(session, case.id, "F999999")


def test_files_are_scoped_to_their_case(logged_in, originals):
    _, cases, intake, session, case = logged_in
    other = cases.create_case(session, "21-CVD-1")
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    assert intake.files(session, other.id) == []
    assert intake.batches(session, other.id) == []
    (row,) = intake.files(session, case.id, limit=1)
    with pytest.raises(UnknownFileError):
        intake.get_file(session, other.id, row.file_id)


def test_empty_tree_is_an_empty_batch(logged_in, tmp_path):
    _, _, intake, session, case = logged_in
    empty = tmp_path / "empty"
    empty.mkdir()
    batch = intake.intake(session, case.id, str(empty), SourceContext.LOCAL_DISK)
    assert (batch.files_seen, batch.files_new, batch.files_updated, batch.files_deferred) == (0, 0, 0, 0)
    assert intake.files(session, case.id) == []


def test_unknown_root_rejected(logged_in, tmp_path):
    _, _, intake, session, case = logged_in
    with pytest.raises(RootNotFoundError):
        intake.intake(session, case.id, str(tmp_path / "missing"), SourceContext.LOCAL_DISK)
    a_file = tmp_path / "file.txt"
    a_file.write_bytes(b"x")
    with pytest.raises(RootNotFoundError):
        intake.intake(session, case.id, str(a_file), SourceContext.LOCAL_DISK)
    assert intake.batches(session, case.id) == []


def test_unknown_case_rejected(logged_in, originals):
    _, _, intake, session, _ = logged_in
    with pytest.raises(CaseNotFoundError):
        intake.intake(session, 999, str(originals), SourceContext.LOCAL_DISK)
    with pytest.raises(CaseNotFoundError):
        intake.files(session, 999)
    with pytest.raises(CaseNotFoundError):
        intake.batches(session, 999)


def test_stop_aborts(logged_in, originals):
    _, _, intake, session, case = logged_in
    with pytest.raises(IntakeAbortedError):
        intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK, stop=lambda: True)


def test_progress_is_reported_with_known_phases(logged_in, originals):
    _, _, intake, session, case = logged_in
    ticks: list[Progress] = []
    intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK, on_progress=ticks.append)
    assert ticks, "at least one progress tick"
    assert {t.phase for t in ticks} <= {INTAKE_PHASE_WALK, INTAKE_PHASE_HASH, INTAKE_PHASE_OCR_GATE}
    for t in ticks:
        assert t.done >= 0
        if t.total:
            assert t.done <= t.total


def test_logged_out_session_rejected(logged_in, originals):
    auth, _, intake, session, case = logged_in
    auth.logout(session)
    for call in (
        lambda: intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK),
        lambda: intake.files(session, case.id),
        lambda: intake.get_file(session, case.id, "F000001"),
        lambda: intake.batches(session, case.id),
    ):
        with pytest.raises(SessionExpiredError):
            call()


def test_a_moved_file_keeps_its_id_and_a_copy_does_not(logged_in, tmp_path):
    _auth, _cases, intake, session, case = logged_in
    root = tmp_path / "moving"
    root.mkdir()
    (root / "a.txt").write_text("same content", encoding="utf-8")
    intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    first = intake.files(session, case.id)[0]
    (root / "a.txt").rename(root / "b.txt")
    batch = intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    assert (batch.files_new, batch.files_updated) == (0, 1)
    moved = intake.files(session, case.id)
    assert [(f.file_id, f.original_filename) for f in moved] == [(first.file_id, "b.txt")]
    assert "a.txt" in moved[0].notes
    (root / "c.txt").write_text("same content", encoding="utf-8")
    assert intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK).files_new == 1
    assert len(intake.files(session, case.id)) == 2


def test_a_preserved_original_email_is_recorded_but_deferred(logged_in, tmp_path):
    _auth, _cases, intake, session, case = logged_in
    folder = tmp_path / "mail" / MAIL_ORIGINALS_FOLDER
    folder.mkdir(parents=True)
    (folder / "one.eml").write_bytes(b"Subject: hi\r\n\r\nbody")
    intake.intake(session, case.id, str(tmp_path / "mail"), SourceContext.LOCAL_DISK)
    assert [r.phase2_status for r in intake.files(session, case.id)] == [Phase2Status.DEFERRED]
