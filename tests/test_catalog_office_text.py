"""The classifier reads office and e-mail text natively (contract change for #51).

``read_pages`` is what the classifier calls for a ``text_doc`` record; these
tests build minimal .xlsx / .pptx / .eml files with the stdlib.
"""

from __future__ import annotations

import zipfile
from datetime import datetime, timezone
from pathlib import Path

from contracts import FileRecord, Medium, OcrQualityStatus, Phase2Status, SourceContext
from src.features.catalog_engine import read_pages

SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
NOW = datetime(2026, 10, 20, tzinfo=timezone.utc)


def _record(path: Path) -> FileRecord:
    return FileRecord(
        file_id="F000001", case_id=1, sha256="0" * 64, intake_date=NOW, last_seen=NOW,
        original_path=str(path), original_filename=path.name, medium=Medium.TEXT_DOC,
        mime_type="", byte_size=path.stat().st_size, pages=None,
        ocr_quality_status=OcrQualityStatus.NEEDS_REVIEW, ocr_char_count_first5pages=None,
        ocr_chars_per_page_avg=None, needs_reocr=False, source_context=SourceContext.LOCAL_DISK,
        batch_id="B1", phase2_status=Phase2Status.QUEUED,
    )


def _sheet(rows: str) -> str:
    return f'<worksheet xmlns="{SHEET_NS}"><sheetData>{rows}</sheetData></worksheet>'


def test_xlsx_one_page_per_sheet_with_shared_and_inline_strings(tmp_path):
    path = tmp_path / "ledger.xlsx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/sharedStrings.xml",
                    f'<sst xmlns="{SHEET_NS}"><si><t>Rent</t></si><si><r><t>20-CVD-</t></r><r><t>6144</t></r></si></sst>')
        zf.writestr("xl/worksheets/sheet1.xml", _sheet(
            '<row><c t="s"><v>0</v></c><c><v>1200</v></c></row>'
            '<row><c t="inlineStr"><is><t>Deposit &amp; fees</t></is></c></row>'))
        zf.writestr("xl/worksheets/sheet10.xml", _sheet('<row><c t="s"><v>1</v></c></row>'))
        zf.writestr("xl/worksheets/sheet2.xml", _sheet('<row><c><v>7</v></c></row>'))
    reading = read_pages(_record(path), 5)
    assert reading.raw_pages == ("Rent\t1200\nDeposit & fees", "7", "20-CVD-6144")
    assert reading.total_pages == 3 and not reading.failed


def test_pptx_one_page_per_slide(tmp_path):
    path = tmp_path / "deck.pptx"
    slide = '<p:sld xmlns:p="p" xmlns:a="{ns}"><a:p><a:r><a:t>{a}</a:t></a:r><a:r><a:t>{b}</a:t></a:r></a:p><a:p><a:r><a:t>{c}</a:t></a:r></a:p></p:sld>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ppt/slides/slide1.xml", slide.format(ns=DRAWING_NS, a="Notice of ", b="Hearing", c="Courtroom 3"))
        zf.writestr("ppt/slides/slide2.xml", slide.format(ns=DRAWING_NS, a="Exhibit", b=" A", c="Photos"))
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", "<Relationships/>")
    reading = read_pages(_record(path), 1)
    assert reading.raw_pages == ("Notice of Hearing\nCourtroom 3",)
    assert reading.total_pages == 2 and not reading.failed


def test_eml_headers_and_plain_body(tmp_path):
    path = tmp_path / "message.eml"
    path.write_bytes(
        b"From: White <white@example.com>\r\nTo: me@example.com\r\nSubject: 20-CVD-6144 hearing\r\n"
        b"Date: Fri, 01 Mar 2024 12:00:00 +0000\r\nMIME-Version: 1.0\r\n"
        b"Content-Type: multipart/alternative; boundary=XX\r\n\r\n"
        b"--XX\r\nContent-Type: text/plain\r\n\r\nSee you in court.\r\n"
        b"--XX\r\nContent-Type: text/html\r\n\r\n<p>See you in <b>court</b>.</p>\r\n--XX--\r\n"
    )
    (text,) = read_pages(_record(path), 5).raw_pages
    assert text.startswith("From: White <white@example.com>\nTo: me@example.com\nDate: ")
    assert "Subject: 20-CVD-6144 hearing" in text
    assert text.rstrip().endswith("See you in court.")
    assert "<p>" not in text


def test_eml_html_only_body_is_stripped(tmp_path):
    path = tmp_path / "html.eml"
    path.write_bytes(b"Subject: hi\r\nContent-Type: text/html\r\n\r\n<p>Order <b>entered</b></p>\r\n")
    (text,) = read_pages(_record(path), 5).raw_pages
    assert "<" not in text and "Order" in text and "entered" in text


def test_corrupt_office_file_is_a_reading_failure(tmp_path):
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not a zip")
    assert read_pages(_record(path), 5).failed
