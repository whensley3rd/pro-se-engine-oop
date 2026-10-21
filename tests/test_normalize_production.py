"""Behaviour of ``ProductionNormalizer`` beyond the contract tests: archives,
images and OCR, unsupported types, the tool pre-flight, failure retry and
the workspace layout ported from the original engine."""

from __future__ import annotations

import csv
import hashlib
import zipfile
from pathlib import Path

import pytest

from contracts import NormalizeStep, ToolUnavailableError
from src.features import normalize as mod
from tests.conftest import _production_normalize
from tests.test_contract_normalize import PDF_BYTES

TEXT = b"the quick brown fox\n"


@pytest.fixture
def services(tmp_path: Path):
    auth, cases, normalizer = _production_normalize(tmp_path)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    return normalizer, session, case


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    return root


def _image_with_text(path: Path, text: str = "EXHIBIT 12") -> None:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 200), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 72)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((40, 60), text, fill="black", font=font)
    img.save(path)


def _pdf_text(path: Path) -> str:
    import fitz

    with fitz.open(path) as doc:
        return " ".join(page.get_text() for page in doc)


def _rows_by_name(normalizer, session, case):
    return {Path(r.source_path).name: r for r in normalizer.manifest(session, case.id)}


# --------------------------------------------------------------------------- #
# Layout
# --------------------------------------------------------------------------- #


def test_named_workspaces_have_separate_default_folders_without_case_numbers(services, source, tmp_path):
    normalizer, session, _ = services
    first = normalizer._cases.create_workspace(session, 'Bannon')
    second = normalizer._cases.create_workspace(session, '../Godwin')
    (source / 'notes.txt').write_text('Original attorney workspace notes. ' * 20)
    a = normalizer.normalize(session, first.id, str(source))
    b = normalizer.normalize(session, second.id, str(source))
    assert a.files_converted == b.files_converted == 1
    assert first.case_number == second.case_number == ''
    assert Path(a.normalized_root).is_relative_to(tmp_path / 'workspace' / first.folder_name)
    assert Path(b.normalized_root).is_relative_to(tmp_path / 'workspace' / second.folder_name)
    assert a.normalized_root != b.normalized_root
    assert normalizer.manifest(session, first.id)[0].output_path != normalizer.manifest(session, second.id)[0].output_path


def test_workspace_layout_and_csv_mirror(services, source, tmp_path):
    normalizer, session, case = services
    (source / "b.pdf").write_bytes(PDF_BYTES)
    report = normalizer.normalize(session, case.id, str(source))

    case_dir = tmp_path / "workspace" / case.case_number / "_Intake"
    assert Path(report.normalized_root) == case_dir / "02_Normalized"
    for sub in ("01_Originals/Zipped", "01_Originals/Converted", "01_Originals/Scanned", "02_Normalized"):
        assert (case_dir / sub).is_dir()
    assert (case_dir / "01_Originals" / "b.pdf").is_file()       # flattened copy
    assert (case_dir / "02_Normalized" / "b.pdf").is_file()      # the output

    with (case_dir / "manifest.csv").open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [r["OriginalFilename"] for r in rows] == ["b.pdf"]
    assert rows[0]["ConversionStep"] == "flatten"
    assert rows[0]["SHA256_Original"] == hashlib.sha256(PDF_BYTES).hexdigest()


def test_workspace_inside_source_is_not_reprocessed(services, source, tmp_path):
    normalizer, session, case = services
    (source / "b.pdf").write_bytes(PDF_BYTES)
    nested = mod.ProductionNormalizer(tmp_path / "cases.db", normalizer._auth, normalizer._cases, source / "ws")
    first = nested.normalize(session, case.id, str(source))
    assert first.files_copied == 1
    second = nested.normalize(session, case.id, str(source))
    assert second.files_skipped == 1 and second.files_copied == 0
    assert len(nested.manifest(session, case.id)) == 1


def test_nested_folders_flatten_with_unique_names(services, source):
    normalizer, session, case = services
    (source / "x").mkdir()
    (source / "y").mkdir()
    (source / "x" / "same.txt").write_bytes(b"one\n")
    (source / "y" / "same.txt").write_bytes(b"two\n")
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_converted == 2
    outputs = sorted(Path(r.output_path).name for r in normalizer.manifest(session, case.id))
    assert outputs == ["same.pdf", "same_0001.pdf"]


def test_duplicate_content_is_skipped(services, source):
    normalizer, session, case = services
    (source / "a.txt").write_bytes(TEXT)
    (source / "copy of a.txt").write_bytes(TEXT)
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_converted == 1 and report.files_skipped == 1
    assert len(normalizer.manifest(session, case.id)) == 1


def test_junk_files_are_ignored(services, source):
    normalizer, session, case = services
    (source / "Thumbs.db").write_bytes(b"junk")
    (source / "shortcut.lnk").write_bytes(b"junk")
    (source / "a.txt").write_bytes(TEXT)
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_converted == 1 and report.files_skipped == 0
    assert len(normalizer.manifest(session, case.id)) == 1


# --------------------------------------------------------------------------- #
# Archives, conversion, unsupported
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(mod._find_tessdata() is None, reason="Tesseract is not installed")
def test_zip_members_are_extracted_flat_and_nested_archives_followed(services, source, tmp_path):
    normalizer, session, case = services
    inner = tmp_path / "inner.zip"
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("deep/c.txt", "inner text\n")
    with zipfile.ZipFile(source / "bundle.zip", "w") as z:
        z.writestr("folder/sub/a.txt", TEXT)
        z.writestr("b.pdf", PDF_BYTES)
        z.writestr("folder/Thumbs.db", "junk")
        z.write(inner, "inner.zip")

    report = normalizer.normalize(session, case.id, str(source))
    assert report.archives_extracted == 2
    assert report.files_converted == 2 and report.files_copied == 1
    assert report.failed_sources == ()

    rows = _rows_by_name(normalizer, session, case)
    assert rows["bundle.zip"].last_step is NormalizeStep.UNZIP and rows["bundle.zip"].output_path == ""
    assert "3 member(s) extracted" in rows["bundle.zip"].notes
    assert rows["a.txt"].last_step is NormalizeStep.CONVERT
    assert "extracted from" in rows["a.txt"].notes and rows["a.txt"].notes.endswith("bundle.zip")
    assert rows["c.txt"].last_step is NormalizeStep.CONVERT
    assert "Thumbs.db" not in rows

    originals = tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals"
    assert (originals / "Zipped" / "bundle.zip").is_file()
    assert (originals / "Zipped" / "inner.zip").is_file()
    assert not (originals / "bundle.zip").exists()
    assert len(list(Path(report.normalized_root).iterdir())) == 3


def test_unsupported_type_has_no_output(services, source, tmp_path):
    normalizer, session, case = services
    (source / "notes.rtf").write_bytes(b"{\\rtf1 not supported}")
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_unsupported == 1 and report.files_skipped == 0 and report.failed_sources == ()
    (row,) = normalizer.manifest(session, case.id)
    assert row.output_path == "" and row.output_sha256 == ""
    assert row.last_step is NormalizeStep.FLATTEN
    assert "unsupported type .rtf" in row.notes
    assert (tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals" / "notes.rtf").is_file()
    assert list(Path(report.normalized_root).iterdir()) == []


def test_text_conversion_keeps_the_words(services, source):
    normalizer, session, case = services
    (source / "a.txt").write_bytes(TEXT)
    normalizer.normalize(session, case.id, str(source))
    (row,) = normalizer.manifest(session, case.id)
    assert "quick brown fox" in _pdf_text(Path(row.output_path))


@pytest.mark.skipif(mod._find_tessdata() is None, reason="Tesseract is not installed")
def test_image_is_converted_and_ocred(services, source, tmp_path):
    normalizer, session, case = services
    _image_with_text(source / "scan.png")
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_ocred == 1 and report.failed_sources == ()
    (row,) = normalizer.manifest(session, case.id)
    assert row.last_step is NormalizeStep.OCR
    assert "EXHIBIT" in _pdf_text(Path(row.output_path)).upper()

    originals = tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals"
    assert (originals / "Converted" / "scan.png").is_file()     # pre-conversion original
    assert (originals / "Scanned" / "scan.pdf").is_file()       # pre-OCR PDF


@pytest.mark.skipif(mod._find_tessdata() is None, reason="Tesseract is not installed")
def test_scanned_pdf_is_ocred_but_text_pdf_is_copied(services, source):
    import fitz

    normalizer, session, case = services
    _image_with_text(source / "page.png")
    with fitz.open(source / "page.png") as img:
        (source / "scanned.pdf").write_bytes(img.convert_to_pdf())
    (source / "page.png").unlink()
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "This PDF already has a text layer. " * 3)
        doc.save(source / "digital.pdf")

    report = normalizer.normalize(session, case.id, str(source))
    rows = _rows_by_name(normalizer, session, case)
    assert report.files_ocred == 1 and report.files_copied == 1
    assert rows["scanned.pdf"].last_step is NormalizeStep.OCR
    assert rows["digital.pdf"].last_step is NormalizeStep.FLATTEN
    assert "EXHIBIT" in _pdf_text(Path(rows["scanned.pdf"].output_path)).upper()


# --------------------------------------------------------------------------- #
# Tools and failures
# --------------------------------------------------------------------------- #


def test_missing_ocr_tool_is_reported_before_anything_is_written(services, source, tmp_path, monkeypatch):
    normalizer, session, case = services
    (source / "photo.jpg").write_bytes(b"not an image")
    monkeypatch.setattr(mod, "_find_tessdata", lambda: None)
    with pytest.raises(ToolUnavailableError) as info:
        normalizer.normalize(session, case.id, str(source))
    assert info.value.tool == "tesseract"
    assert not (tmp_path / "workspace").exists()
    assert normalizer.manifest(session, case.id) == []


def test_ocr_tool_not_required_when_nothing_needs_ocr(services, source, monkeypatch):
    normalizer, session, case = services
    (source / "a.txt").write_bytes(TEXT)
    (source / "b.pdf").write_bytes(PDF_BYTES)
    monkeypatch.setattr(mod, "_find_tessdata", lambda: None)
    report = normalizer.normalize(session, case.id, str(source))
    assert report.failed_sources == ()


def test_per_file_failure_is_recorded_and_retried(services, source, monkeypatch):
    normalizer, session, case = services
    (source / "a.txt").write_bytes(TEXT)
    (source / "b.pdf").write_bytes(PDF_BYTES)

    def broken(src, dest):
        raise RuntimeError("converter exploded")

    monkeypatch.setattr(mod, "_to_pdf", broken)
    first = normalizer.normalize(session, case.id, str(source))
    assert first.failed_sources == (str(source / "a.txt"),)
    assert first.files_copied == 1
    rows = _rows_by_name(normalizer, session, case)
    assert rows["a.txt"].output_path == "" and "converter exploded" in rows["a.txt"].notes

    monkeypatch.undo()
    second = normalizer.normalize(session, case.id, str(source))
    assert second.failed_sources == () and second.files_converted == 1 and second.files_skipped == 1
    rows = normalizer.manifest(session, case.id)
    assert [r.last_step for r in rows] == [NormalizeStep.CONVERT, NormalizeStep.FLATTEN, NormalizeStep.CONVERT]
    assert rows[-1].output_path.endswith(".pdf")


def test_stop_mid_run_keeps_rows_already_written(services, source):
    from contracts import NormalizeAbortedError

    normalizer, session, case = services
    for i in range(3):
        (source / f"{i}.txt").write_bytes(f"file {i}\n".encode())
    recorded: list[str] = []

    def progress(tick) -> None:
        if tick.phase == NormalizeStep.MANIFEST.value:
            recorded.append(tick.current)

    with pytest.raises(NormalizeAbortedError):
        normalizer.normalize(session, case.id, str(source), on_progress=progress, stop=lambda: bool(recorded))
    kept = normalizer.manifest(session, case.id)
    assert len(kept) == 1 and kept[0].output_path.endswith(".pdf")
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_skipped == 1 and report.files_converted == 2


def test_progress_totals_never_dip(services, source):
    normalizer, session, case = services
    for i in range(3):
        (source / f"{i}.txt").write_bytes(f"file {i}\n".encode())
    ticks = []
    normalizer.normalize(session, case.id, str(source), on_progress=ticks.append)
    total_bytes = sum(path.stat().st_size for path in source.iterdir())
    assert {tick.total for tick in ticks} == {total_bytes}
    assert [tick.done for tick in ticks] == sorted(tick.done for tick in ticks)
    assert ticks[-1].done == total_bytes and ticks[-1].phase == NormalizeStep.MANIFEST.value
    assert ticks[-1].current.endswith("(~0m 0s remaining)")
