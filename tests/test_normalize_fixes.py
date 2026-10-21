"""Reference fixes ported into ``ProductionNormalizer`` (issue #51): parallel
image conversion, OCR tool folders added to ``PATH``, and the SQLite settings
that stopped "database is locked" errors."""

from __future__ import annotations

import os
import sqlite3
from concurrent.futures import Future
from pathlib import Path

import pytest

from contracts import NormalizeAbortedError, NormalizeStep
from src.features import normalize as mod
from tests.test_normalize_production import _image_with_text, _pdf_text, _rows_by_name, services, source  # noqa: F401

needs_tesseract = pytest.mark.skipif(mod._find_tessdata() is None, reason="Tesseract is not installed")


# --------------------------------------------------------------------------- #
# Parallel image conversion
# --------------------------------------------------------------------------- #


@needs_tesseract
def test_images_convert_in_a_pool_sized_by_cpu_count(services, source, monkeypatch):
    normalizer, session, case = services
    for i in range(3):
        _image_with_text(source / f"scan{i}.png", f"EXHIBIT {i}")
    sizes: list[int | None] = []

    class Recording(mod.ProcessPoolExecutor):
        def __init__(self, max_workers=None):
            sizes.append(max_workers)
            super().__init__(max_workers=max_workers)

    monkeypatch.setattr(mod, "ProcessPoolExecutor", Recording)
    report = normalizer.normalize(session, case.id, str(source))
    assert sizes == [os.cpu_count() or 1]
    assert report.files_ocred == 3 and report.failed_sources == ()
    rows = normalizer.manifest(session, case.id)
    assert [Path(r.source_path).name for r in rows] == ["scan0.png", "scan1.png", "scan2.png"]   # submission order
    assert all(r.last_step is NormalizeStep.OCR for r in rows)


class _HeldPool:
    """Stands in for the process pool: a conversion reports not done until
    its result is asked for, then runs inline. Makes ordering deterministic."""

    def __init__(self, max_workers=None):
        pass

    def submit(self, fn, *args):
        future: Future = Future()
        real_result = future.result

        def result(timeout=None):
            if not future.done():
                try:
                    future.set_result(fn(*args))
                except Exception as exc:  # noqa: BLE001 - handed to the caller like a real pool
                    future.set_exception(exc)
            return real_result(timeout)

        future.result = result
        return future

    def shutdown(self, wait=True, cancel_futures=False):
        pass


@needs_tesseract
def test_pending_conversion_name_is_not_reused_by_a_later_copy(services, source, tmp_path, monkeypatch):
    import fitz

    monkeypatch.setattr(mod, "ProcessPoolExecutor", _HeldPool)
    normalizer, session, case = services
    (source / "1").mkdir()
    (source / "2").mkdir()
    _image_with_text(source / "1" / "a.png")       # walked first: claims a.pdf for its conversion
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "This PDF already has a text layer. " * 3)
        doc.save(source / "2" / "a.pdf")
    report = normalizer.normalize(session, case.id, str(source))
    assert report.files_ocred == 1 and report.files_copied == 1 and report.failed_sources == ()

    rows = _rows_by_name(normalizer, session, case)
    assert "EXHIBIT" in _pdf_text(Path(rows["a.png"].output_path)).upper()
    assert "text layer" in _pdf_text(Path(rows["a.pdf"].output_path))
    originals = tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals"
    assert "text layer" in _pdf_text(originals / "a_0001.pdf")                 # the flattened copy, not overwritten
    assert sorted(p.name for p in (originals / "Scanned").iterdir()) == ["a.pdf"]  # the converted image


@needs_tesseract
def test_abort_removes_placeholders_of_cancelled_conversions(services, source, tmp_path, monkeypatch):
    class CancellingPool(_HeldPool):
        def submit(self, fn, *args):
            future: Future = Future()
            future.cancel()
            return future

    monkeypatch.setattr(mod, "ProcessPoolExecutor", CancellingPool)
    normalizer, session, case = services
    _image_with_text(source / "a.png")
    _image_with_text(source / "b.png")
    checks = iter([False, False, False])    # pre-flight x2, submit a.png, then abort before finishing it
    with pytest.raises(NormalizeAbortedError):
        normalizer.normalize(session, case.id, str(source), stop=lambda: next(checks, True))
    originals = tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals"
    assert [p.name for p in originals.iterdir() if p.is_file() and p.stat().st_size == 0] == []
    assert normalizer.manifest(session, case.id) == []


@needs_tesseract
def test_failed_conversion_is_recorded_and_leaves_no_placeholder(services, source, tmp_path):
    normalizer, session, case = services
    (source / "photo.jpg").write_bytes(b"not an image")
    report = normalizer.normalize(session, case.id, str(source))
    assert report.failed_sources == (str(source / "photo.jpg"),)
    (row,) = normalizer.manifest(session, case.id)
    assert row.output_path == "" and row.last_step is NormalizeStep.CONVERT
    originals = tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals"
    assert not (originals / "photo.pdf").exists()


# --------------------------------------------------------------------------- #
# OCR tools outside PATH
# --------------------------------------------------------------------------- #


def test_known_tool_folders_are_added_to_path_once(monkeypatch, tmp_path):
    gs = tmp_path / "gs" / "gs10.03.1" / "bin"
    tess = tmp_path / "Tesseract-OCR"
    gs.mkdir(parents=True)
    tess.mkdir()
    monkeypatch.setattr(mod, "_TOOL_DIR_PATTERNS", (str(tmp_path / "gs" / "gs*" / "bin"), str(tess), str(tmp_path / "absent")))
    monkeypatch.setenv("PATH", str(tmp_path / "already"))

    mod._add_tool_dirs_to_path()
    mod._add_tool_dirs_to_path()
    assert os.environ["PATH"].split(os.pathsep) == [str(tmp_path / "already"), str(gs), str(tess)]


def test_folder_already_on_path_is_not_repeated(monkeypatch, tmp_path):
    tess = tmp_path / "Tesseract-OCR"
    tess.mkdir()
    monkeypatch.setattr(mod, "_TOOL_DIR_PATTERNS", (str(tess),))
    monkeypatch.setenv("PATH", str(tess) + os.sep)
    mod._add_tool_dirs_to_path()
    assert os.environ["PATH"] == str(tess) + os.sep


def test_path_is_extended_before_tesseract_is_looked_up(services, source, monkeypatch):
    normalizer, session, case = services
    (source / "photo.jpg").write_bytes(b"not an image")
    calls: list[str] = []
    monkeypatch.setattr(mod, "_add_tool_dirs_to_path", lambda: calls.append("path"))
    monkeypatch.setattr(mod, "_find_tessdata", lambda: calls.append("tessdata"))
    with pytest.raises(mod.ToolUnavailableError):
        normalizer.normalize(session, case.id, str(source))
    assert calls == ["path", "tessdata"]


# --------------------------------------------------------------------------- #
# SQLite under parallel workers
# --------------------------------------------------------------------------- #


def test_manifest_connection_waits_on_locks_and_syncs_normal(services):
    normalizer, _, _ = services
    assert normalizer._db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert normalizer._db.execute("PRAGMA synchronous").fetchone()[0] == 1      # NORMAL


def test_record_waits_for_another_writer(services, tmp_path, source):
    normalizer, session, case = services
    (source / "b.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    other = sqlite3.connect(str(tmp_path / "cases.db"), timeout=0, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    import threading

    threading.Timer(0.5, other.rollback).start()
    report = normalizer.normalize(session, case.id, str(source))
    other.close()
    assert report.failed_sources == () and len(normalizer.manifest(session, case.id)) == 1


def test_ocr_named_copies_are_ignored(services, source):
    normalizer, session, case = services
    (source / "scan_OCR.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (source / "scan_ocr.txt").write_text("already extracted")
    (source / "keep.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")

    report = normalizer.normalize(session, case.id, str(source))

    assert report.files_copied == 1
    assert [Path(row.source_path).name for row in normalizer.manifest(session, case.id)] == ["keep.pdf"]


def test_manifest_reuses_hash_computed_during_dedup_pass(services, source, monkeypatch):
    normalizer, session, case = services
    source_file = source / "source.pdf"
    source_file.write_bytes(b"%PDF-1.4\n%%EOF\n")
    original_sha256 = mod._sha256
    source_hashes = []

    def record_source_hash(path):
        if path.is_relative_to(source):
            source_hashes.append(path)
        return original_sha256(path)

    monkeypatch.setattr(mod, "_sha256", record_source_hash)

    normalizer.normalize(session, case.id, str(source))

    assert source_hashes == [source_file]


def test_native_office_email_and_text_files_extract_to_searchable_pdfs(services, source, tmp_path):
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation
    from pptx.util import Inches

    document = Document()
    document.add_paragraph("DOCX evidence phrase")
    document.save(source / "evidence.docx")

    workbook = Workbook()
    workbook.active.title = "Evidence"
    workbook.active.append(["XLSX evidence phrase"])
    workbook.save(source / "evidence.xlsx")

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    textbox = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1))
    textbox.text = "PPTX evidence phrase"
    presentation.save(source / "evidence.pptx")

    (source / "evidence.eml").write_text(
        "From: sender@example.com\n"
        "To: recipient@example.com\n"
        "Subject: EML evidence subject\n"
        "Content-Type: text/plain; charset=utf-8\n\n"
        "EML evidence phrase",
        encoding="utf-8",
    )
    (source / "evidence.txt").write_text("TXT evidence phrase", encoding="utf-8")

    normalizer, session, case = services
    report = normalizer.normalize(session, case.id, str(source))
    rows = _rows_by_name(normalizer, session, case)

    assert report.files_converted == 5 and report.files_unsupported == 0
    assert report.failed_sources == ()
    for name, phrase in (
        ("evidence.docx", "DOCX evidence phrase"),
        ("evidence.xlsx", "XLSX evidence phrase"),
        ("evidence.pptx", "PPTX evidence phrase"),
        ("evidence.eml", "EML evidence phrase"),
        ("evidence.txt", "TXT evidence phrase"),
    ):
        row = rows[name]
        assert row.last_step is NormalizeStep.CONVERT
        assert phrase in _pdf_text(Path(row.output_path))
        assert (tmp_path / "workspace" / case.case_number / "_Intake" / "01_Originals" / "Converted" / name).is_file()
        assert (source / name).is_file()
