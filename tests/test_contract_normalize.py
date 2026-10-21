"""Contract tests for ``Normalizer``. Run against every implementation."""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import pytest

from contracts import (
    AppError,
    CaseNotFoundError,
    CaseSettings,
    ManifestEntry,
    NormalizeAbortedError,
    NormalizeError,
    NormalizeReport,
    NormalizeStep,
    PASS_THROUGH_EXTENSIONS,
    Progress,
    SessionExpiredError,
    SourceNotFoundError,
    ToolUnavailableError,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n2 0 obj << /Type /Font >> endobj\n%%EOF\n"
TREE: dict[str, bytes] = {"notes/a.txt": b"hello world\n", "b.pdf": PDF_BYTES}
OFFICE: dict[str, bytes] = {
    "letter.docx": b"PK\x03\x04 docx stand-in",
    "ledger.xlsx": b"PK\x03\x04 xlsx stand-in",
    "deck.pptx": b"PK\x03\x04 pptx stand-in",
    "message.eml": b"From: a@example.com\r\nSubject: hi\r\n\r\nbody\r\n",
}

#: Implementations that predate a contract addition; their tests for it are
#: expected to fail until the named feature session implements it.
PENDING = {"production": "#51: pass-through and byte progress not implemented yet"}


def _pending(request: pytest.FixtureRequest) -> None:
    impl = request.node.callspec.params["normalize_services"]
    if impl in PENDING:
        request.applymarker(pytest.mark.xfail(reason=PENDING[impl], strict=False))


@pytest.fixture
def logged_in(normalize_services):
    auth, cases, normalizer = normalize_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    return auth, cases, normalizer, session, case


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    for rel, data in TREE.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def _snapshot(root: Path) -> dict[Path, tuple[int, str]]:
    return {
        p.relative_to(root): (p.stat().st_size, hashlib.sha256(p.read_bytes()).hexdigest())
        for p in root.rglob("*")
        if p.is_file()
    }


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (NormalizeError, SourceNotFoundError, ToolUnavailableError, NormalizeAbortedError):
        assert issubclass(exc, AppError)
    assert ToolUnavailableError("tesseract").tool == "tesseract"


def test_steps_are_the_pipeline_in_order():
    assert [s.value for s in NormalizeStep] == ["flatten", "unzip", "convert", "ocr", "manifest"]


def test_dataclasses_are_frozen():
    fields = {f.name for f in dataclasses.fields(NormalizeReport)}
    assert {
        "files_copied", "archives_extracted", "files_converted", "files_ocred",
        "files_skipped", "files_unsupported", "failed_sources", "files_passed_through",
    } <= fields
    assert {"source_sha256", "output_sha256", "last_step"} <= {f.name for f in dataclasses.fields(ManifestEntry)}


def test_pass_through_extensions_are_office_and_mail_files():
    assert PASS_THROUGH_EXTENSIONS == frozenset({".docx", ".xlsx", ".pptx", ".eml"})


def test_progress_bytes_default_to_unreported():
    tick = Progress("flatten", 1, 2)
    assert (tick.done_bytes, tick.total_bytes) == (0, 0)
    assert Progress("flatten", 1, 2, "a.pdf", 10, 20).total_bytes == 20
    with pytest.raises(dataclasses.FrozenInstanceError):
        tick.done_bytes = 5  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# normalize()
# --------------------------------------------------------------------------- #


def test_normalize_produces_pdfs_and_a_manifest(logged_in, source):
    _, _, normalizer, session, case = logged_in
    report = normalizer.normalize(session, case.id, str(source))
    assert isinstance(report, NormalizeReport)
    assert report.case_id == case.id
    assert report.started_at.tzinfo is not None and report.finished_at.tzinfo is not None
    assert report.files_skipped == 0 and report.files_unsupported == 0
    assert report.failed_sources == ()
    assert report.files_copied + report.files_converted + report.files_ocred == len(TREE)

    rows = normalizer.manifest(session, case.id)
    assert len(rows) == len(TREE)
    by_source = {Path(r.source_path).name: r for r in rows}
    for rel, data in TREE.items():
        r = by_source[Path(rel).name]
        assert r.source_sha256 == hashlib.sha256(data).hexdigest()
        assert r.recorded_at.tzinfo is not None
        out = Path(r.output_path)
        assert out.is_absolute() and out.is_file()
        assert out.suffix.lower() == ".pdf"
        assert Path(report.normalized_root) in out.parents
        assert r.output_sha256 == hashlib.sha256(out.read_bytes()).hexdigest()
    assert by_source["a.txt"].last_step is NormalizeStep.CONVERT
    assert by_source["b.pdf"].last_step in (NormalizeStep.FLATTEN, NormalizeStep.OCR)


def test_rerun_skips_already_processed_sources(logged_in, source):
    _, _, normalizer, session, case = logged_in
    normalizer.normalize(session, case.id, str(source))
    before = normalizer.manifest(session, case.id)
    second = normalizer.normalize(session, case.id, str(source))
    assert second.files_skipped == len(TREE)
    assert second.files_copied + second.files_converted + second.files_ocred == 0
    assert normalizer.manifest(session, case.id) == before


def test_workspace_setting_is_honoured(logged_in, source, tmp_path):
    _, cases, normalizer, session, case = logged_in
    workspace = tmp_path / "chosen workspace"
    cases.update_settings(session, case.id, CaseSettings(case_no=case.case_number, workspace_path=str(workspace)))
    report = normalizer.normalize(session, case.id, str(source))
    assert Path(report.normalized_root).is_relative_to(workspace)
    for r in normalizer.manifest(session, case.id):
        assert Path(r.output_path).is_relative_to(workspace)


def test_source_tree_is_untouched(logged_in, source):
    _, _, normalizer, session, case = logged_in
    before = _snapshot(source)
    normalizer.normalize(session, case.id, str(source))
    assert _snapshot(source) == before


def test_unknown_source_rejected(logged_in, tmp_path):
    _, _, normalizer, session, case = logged_in
    with pytest.raises(SourceNotFoundError):
        normalizer.normalize(session, case.id, str(tmp_path / "missing"))
    assert normalizer.manifest(session, case.id) == []


def test_unknown_case_rejected(logged_in, source):
    _, _, normalizer, session, _ = logged_in
    with pytest.raises(CaseNotFoundError):
        normalizer.normalize(session, 999, str(source))
    with pytest.raises(CaseNotFoundError):
        normalizer.manifest(session, 999)


def test_stop_aborts(logged_in, source):
    _, _, normalizer, session, case = logged_in
    with pytest.raises(NormalizeAbortedError):
        normalizer.normalize(session, case.id, str(source), stop=lambda: True)


def test_progress_phases_are_steps(logged_in, source):
    _, _, normalizer, session, case = logged_in
    ticks: list[Progress] = []
    normalizer.normalize(session, case.id, str(source), on_progress=ticks.append)
    assert ticks
    assert {t.phase for t in ticks} <= {s.value for s in NormalizeStep}


def test_logged_out_session_rejected(logged_in, source):
    auth, _, normalizer, session, case = logged_in
    auth.logout(session)
    with pytest.raises(SessionExpiredError):
        normalizer.normalize(session, case.id, str(source))
    with pytest.raises(SessionExpiredError):
        normalizer.manifest(session, case.id)


def test_office_files_pass_through_unchanged(logged_in, tmp_path, request):
    _pending(request)
    _, _, normalizer, session, case = logged_in
    root = tmp_path / "office"
    root.mkdir()
    for name, data in OFFICE.items():
        (root / name).write_bytes(data)
    report = normalizer.normalize(session, case.id, str(root))
    assert report.files_passed_through == len(OFFICE)
    assert report.files_unsupported == 0 and report.files_converted == 0 and report.failed_sources == ()
    rows = {Path(r.source_path).name: r for r in normalizer.manifest(session, case.id)}
    for name, data in OFFICE.items():
        r = rows[name]
        assert r.last_step is NormalizeStep.FLATTEN
        out = Path(r.output_path)
        assert out.is_file() and Path(report.normalized_root) in out.parents
        assert out.suffix.lower() == Path(name).suffix
        assert out.read_bytes() == data
        assert r.output_sha256 == r.source_sha256


def test_progress_reports_source_bytes(logged_in, source, request):
    _pending(request)
    _, _, normalizer, session, case = logged_in
    ticks: list[Progress] = []
    normalizer.normalize(session, case.id, str(source), on_progress=ticks.append)
    total = sum(len(data) for data in TREE.values())
    assert ticks and all(t.total_bytes == total for t in ticks)
    assert all(0 <= t.done_bytes <= t.total_bytes for t in ticks)
    assert ticks[-1].done_bytes == total
