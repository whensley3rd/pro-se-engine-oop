"""Workspace-backed implementation of ``contracts.Normalizer`` (cataloging Phase 0).

Ported from ``pro-se-litigation-engine/app/normalize.py``. The source tree is
only ever read; every derived file lives under the case workspace, which is
the case's ``workspace_path`` setting or, when that is empty,
``<workspace_root>/<case_number>``::

    <case workspace>/_Intake/
        01_Originals/            flattened copies of every source file
            Zipped/              archives, after extraction
            Converted/           pre-conversion originals (images, text)
            Scanned/             pre-OCR PDFs
        02_Normalized/           the searchable PDFs
        manifest.csv             human-readable copy of the manifest

The manifest of record is a SQLite table in the shared application database;
``manifest.csv`` is appended for people and AI reviewers handed the folder and
is never read back. A row is committed as soon as its file finishes, so an
aborted run keeps what it did and a re-run skips every source sha256 that
already succeeded (failed sources are retried).

Behaviour kept from the original: junk files (``Thumbs.db``, ``.tmp``...) are
ignored, archives are extracted flat with basename-only member names, images
become PDFs and are OCRed, PDFs without a text layer are OCRed with ocrmypdf
and fall back to PyMuPDF's Tesseract binding, and the pre-conversion
originals are moved into the ``01_Originals`` sub-folders. Images convert
in parallel, one worker process per CPU, and on Windows the usual Ghostscript
and Tesseract install folders are added to ``PATH`` when they are missing from
it. The manifest connection waits up to 5 s on a locked database and syncs at
``NORMAL``. Office/email/text files are extracted to searchable PDFs without
an office-suite conversion. OCR-named copies are ignored; idempotence for
other files is by sha256. Audio and other non-convertible files are recorded
with an empty ``output_path`` and counted as unsupported instead of being
passed through, as the contract specifies.
"""

from __future__ import annotations

import csv
import glob
import hashlib
import html.parser
import os
import re
import shutil
import sqlite3
import threading
import time
import zipfile
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path
from typing import Callable

from contracts import (
    CaseRegistry,
    ManifestEntry,
    NormalizeAbortedError,
    NormalizeReport,
    Normalizer,
    NormalizeStep,
    Progress,
    ProgressCallback,
    Session,
    SourceNotFoundError,
    StopCheck,
    StorageError,
    ToolUnavailableError,
    UserAuthenticator,
)

_SKIP_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini", ".gitkeep"})
_SKIP_EXTS = frozenset({".tmp", ".lnk", ".url", ".pyc", ".pyo", ".db", ".ini"})
_ZIP_EXTS = frozenset({".zip"})
_SEVENZIP_EXTS = frozenset({".7z"})
_ARCHIVE_EXTS = _ZIP_EXTS | _SEVENZIP_EXTS
_HEIC_EXTS = frozenset({".heic", ".heif"})
_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".gif", ".webp"}) | _HEIC_EXTS
_TEXT_EXTS = frozenset({".txt", ".md", ".log"})
_OFFICE_TEXT_EXTS = frozenset({".docx", ".xlsx", ".pptx", ".eml"})
_PDF_EXT = ".pdf"

_TOOL_PYMUPDF = "pymupdf"
_TOOL_TESSERACT = "tesseract"
_TOOL_PY7ZR = "py7zr"
_TOOL_PILLOW_HEIF = "pillow-heif"

# Windows install folders the installers often leave off PATH (reference f02d223).
_TOOL_DIR_PATTERNS = (
    r"C:\Program Files\gs\gs*\bin",
    r"C:\Program Files (x86)\gs\gs*\bin",
    r"C:\Program Files\Tesseract-OCR",
    r"C:\Program Files (x86)\Tesseract-OCR",
)
_BUSY_TIMEOUT_MS = 5000

_MAX_ARCHIVE_DEPTH = 3          # zip inside zip inside zip is enough; deeper smells like a bomb
_HASH_CHUNK = 1 << 16
_OCR_DPI = 300
_IMAGE_PDF_DPI = 150
from core.fsname import ILLEGAL as _UNSAFE_NAME_CHARS

_INTAKE_DIR = "_Intake"
_ORIGINALS_DIR = "01_Originals"
_NORMALIZED_DIR = "02_Normalized"
_ZIPPED_DIR = "Zipped"
_CONVERTED_DIR = "Converted"
_SCANNED_DIR = "Scanned"
_MANIFEST_CSV = "manifest.csv"
_CSV_FIELDS = (
    "OriginalPath", "OriginalFilename", "NormalizedFilename", "ConversionStep",
    "SHA256_Original", "SHA256_Normalized", "DateProcessed", "Notes",
)

# PyMuPDF's Tesseract binding goes through Leptonica, which is not thread-safe.
_ocr_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS normalize_manifest (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL,
    source_path   TEXT    NOT NULL,
    source_sha256 TEXT    NOT NULL,
    output_path   TEXT    NOT NULL DEFAULT '',
    output_sha256 TEXT    NOT NULL DEFAULT '',
    last_step     TEXT    NOT NULL,
    recorded_at   TEXT    NOT NULL,
    notes         TEXT    NOT NULL DEFAULT '',
    failed        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS normalize_manifest_case ON normalize_manifest (case_id, source_sha256);
"""
_ROW_COLUMNS = "source_path, source_sha256, output_path, output_sha256, last_step, recorded_at, notes"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# Private data
# --------------------------------------------------------------------------- #


@dataclass
class _Item:
    """One file travelling through the pipeline.

    ``source_path`` is what the manifest records: the path in the source tree
    for a loose file, or the extracted copy's path for an archive member.
    ``work`` is the file's current location in the workspace.
    """

    source_path: str
    sha256: str
    work: Path
    depth: int = 0
    notes: str = ""
    step: NormalizeStep = NormalizeStep.FLATTEN     # the step currently working on it
    converted: bool = False
    image_derived: bool = False
    byte_size: int = 0


@dataclass
class _Plan:
    """Everything the read-only pre-flight learned about the source tree."""

    threshold: int
    new_files: list[tuple[Path, str]] = field(default_factory=list)      # (path, sha256)
    unreadable: list[tuple[Path, str]] = field(default_factory=list)     # (path, error)
    file_sizes: dict[Path, int] = field(default_factory=dict)
    skipped: int = 0
    total_bytes: int = 0
    completed_bytes: int = 0
    pdf_needs_ocr: dict[str, bool] = field(default_factory=dict)         # sha256 -> needs OCR
    needs_ocr_tool: bool = False
    needs_7z: bool = False
    needs_heif: bool = False


@dataclass
class _Counts:
    copied: int = 0
    extracted: int = 0
    converted: int = 0
    ocred: int = 0
    skipped: int = 0
    unsupported: int = 0
    failed: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Workspace:
    """The per-case folder layout. ``create`` is the first write of a run."""

    root: Path

    @property
    def intake(self) -> Path:
        return self.root / _INTAKE_DIR

    @property
    def originals(self) -> Path:
        return self.intake / _ORIGINALS_DIR

    @property
    def zipped(self) -> Path:
        return self.originals / _ZIPPED_DIR

    @property
    def converted(self) -> Path:
        return self.originals / _CONVERTED_DIR

    @property
    def scanned(self) -> Path:
        return self.originals / _SCANNED_DIR

    @property
    def normalized(self) -> Path:
        return self.intake / _NORMALIZED_DIR

    @property
    def manifest_csv(self) -> Path:
        return self.intake / _MANIFEST_CSV

    def create(self) -> None:
        try:
            for d in (self.zipped, self.converted, self.scanned, self.normalized):
                d.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(str(exc)) from exc


_Tick = Callable[[NormalizeStep, str], None]


# --------------------------------------------------------------------------- #
# The implementation
# --------------------------------------------------------------------------- #


class ProductionNormalizer(Normalizer):
    """Flatten / unzip / convert / OCR a source tree into the case workspace.

    Args:
        db_path: Database file shared with the authenticator and case registry;
            holds the manifest of record.
        authenticator: Kept for parity with the other features; sessions are
            validated through ``cases.get_case`` before any other check.
        cases: Resolves the case (``CaseNotFoundError``), supplies the OCR
            text-layer threshold and the case's ``workspace_path``.
        workspace_root: Default location: a case whose ``workspace_path`` is
            empty gets ``<workspace_root>/<case_number>/``.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        workspace_root: str | Path,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._workspace_root = Path(workspace_root).absolute()
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def normalize(
        self,
        session: Session,
        case_id: int,
        source_root: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> NormalizeReport:
        case = self._cases.get_case(session, case_id)
        settings = self._cases.settings(session, case_id)
        source = Path(source_root)
        if not source.is_dir():
            raise SourceNotFoundError(source_root)
        source = source.absolute()
        chosen = settings.workspace_path.strip()
        workspace = _Workspace(Path(chosen).absolute() if chosen else self._workspace_root / case.folder_name)
        started = _now()

        # Read-only pre-flight: what is new, and which tools will it need?
        done = self._done_hashes(case_id)
        plan = _plan(source, workspace, done, settings.ocr_empty_text_threshold, stop)
        engine = _check_tools(plan)

        # First write.
        workspace.create()
        counts = _Counts(skipped=plan.skipped)
        for path, error in plan.unreadable:
            self._record(case_id, workspace, str(path), "", None, NormalizeStep.FLATTEN, f"unreadable: {error}", True)
            counts.failed.append(str(path))

        self._run(case_id, workspace, plan, engine, done, counts, on_progress, stop)

        return NormalizeReport(
            case_id=case_id,
            source_root=str(source),
            normalized_root=str(workspace.normalized),
            started_at=started,
            finished_at=_now(),
            files_copied=counts.copied,
            archives_extracted=counts.extracted,
            files_converted=counts.converted,
            files_ocred=counts.ocred,
            files_skipped=counts.skipped,
            files_unsupported=counts.unsupported,
            failed_sources=tuple(counts.failed),
        )

    def manifest(self, session: Session, case_id: int) -> list[ManifestEntry]:
        self._cases.get_case(session, case_id)
        rows = self._query(
            f"SELECT {_ROW_COLUMNS} FROM normalize_manifest WHERE case_id = ? ORDER BY id", (case_id,)
        )
        return [
            ManifestEntry(
                source_path=src,
                source_sha256=src_sha,
                output_path=out,
                output_sha256=out_sha,
                last_step=NormalizeStep(step),
                recorded_at=datetime.fromisoformat(recorded),
                notes=notes,
            )
            for src, src_sha, out, out_sha, step, recorded, notes in rows
        ]

    # ------------------------------------------------------------------ #
    # Private: the run
    # ------------------------------------------------------------------ #

    def _run(
        self,
        case_id: int,
        ws: _Workspace,
        plan: _Plan,
        engine: _OcrEngine | None,
        done: set[str],
        counts: _Counts,
        on_progress: ProgressCallback | None,
        stop: StopCheck | None,
    ) -> None:
        """Files are handled one at a time on this thread, except that image to
        PDF conversion runs in a process pool (PyMuPDF is not thread-safe)
        while the loop carries on. A converted image is finished here, OCR and
        manifest row, in submission order once its conversion is done. OCR
        stays on this thread: ocrmypdf allows one run per process and already
        spreads each file's pages over every core."""
        pending = list(plan.new_files)      # loose source files, not yet copied
        queue: list[_Item] = []             # archive members waiting their turn
        converting: list[tuple[_Item, Path, Future[None]]] = []     # images in the pool
        pool: ProcessPoolExecutor | None = None
        finished_bytes = plan.completed_bytes
        completed_work_bytes = 0
        started = time.monotonic()

        def tick(step: NormalizeStep, current: str) -> None:
            if on_progress:
                remaining_bytes = max(0, plan.total_bytes - finished_bytes)
                eta = ""
                if remaining_bytes == 0:
                    seconds_left = 0
                elif completed_work_bytes:
                    seconds_left = round(
                        (time.monotonic() - started) * remaining_bytes / completed_work_bytes
                    )
                else:
                    seconds_left = None
                if seconds_left is not None:
                    eta = f" (~{seconds_left // 60}m {seconds_left % 60}s remaining)"
                on_progress(Progress(step.value, finished_bytes, plan.total_bytes, f"{current}{eta}".strip()))

        def fail(item: _Item, exc: Exception) -> None:
            note = f"{type(exc).__name__}: {exc}"
            self._record(case_id, ws, item.source_path, item.sha256, None, item.step, note, True)
            counts.failed.append(item.source_path)

        def settle(item: _Item, work: Callable[[], None]) -> None:
            nonlocal finished_bytes, completed_work_bytes
            try:
                work()
            except NormalizeAbortedError:
                raise
            except Exception as exc:  # noqa: BLE001 - a per-file failure never aborts the run
                fail(item, exc)
            finished_bytes += item.byte_size
            completed_work_bytes += item.byte_size
            tick(NormalizeStep.MANIFEST, item.source_path)

        def finish_image() -> None:
            _check_stop(stop)
            item, pdf, future = converting.pop(0)

            def work() -> None:
                try:
                    future.result()
                except BaseException:
                    pdf.unlink(missing_ok=True)
                    raise
                _move(item.work, ws.converted)
                item.converted = item.image_derived = True
                item.work = pdf
                self._process(case_id, ws, item, plan, engine, done, counts, queue, tick)

            settle(item, work)

        try:
            while pending or queue:
                while converting and converting[0][2].done():
                    finish_image()
                _check_stop(stop)
                if queue:
                    item = queue.pop(0)
                else:
                    path, sha = pending.pop(0)
                    tick(NormalizeStep.FLATTEN, str(path))
                    try:
                        item = _Item(
                            str(path), sha, _copy_unique(path, ws.originals),
                            byte_size=plan.file_sizes[path],
                        )
                    except StorageError as exc:
                        self._record(case_id, ws, str(path), sha, None, NormalizeStep.FLATTEN, f"copy failed: {exc}", True)
                        counts.failed.append(str(path))
                        finished_bytes += plan.file_sizes[path]
                        completed_work_bytes += plan.file_sizes[path]
                        tick(NormalizeStep.MANIFEST, str(path))
                        continue
                if item.work.suffix.lower() not in _IMAGE_EXTS:
                    settle(item, lambda: self._process(case_id, ws, item, plan, engine, done, counts, queue, tick))
                    continue
                item.step = NormalizeStep.CONVERT
                tick(item.step, item.source_path)
                pdf: Path | None = None
                try:
                    pdf = _claim(ws.originals, _UNSAFE_NAME_CHARS.sub("_", item.work.stem) + _PDF_EXT)
                    if pool is None:
                        pool = ProcessPoolExecutor(max_workers=os.cpu_count() or 1)
                    converting.append((item, pdf, pool.submit(_to_pdf, item.work, pdf)))
                except Exception as exc:  # noqa: BLE001 - a broken pool fails this file, not the run
                    if pdf is not None:
                        pdf.unlink(missing_ok=True)
                    fail(item, exc)
                    finished_bytes += item.byte_size
                    completed_work_bytes += item.byte_size
                    tick(NormalizeStep.MANIFEST, item.source_path)
            while converting:
                finish_image()
        finally:
            # On abort, conversions not yet started are cancelled and running
            # ones waited for. Their files stay in 01_Originals with no
            # manifest row, so a re-run processes them again by sha256; the
            # placeholders of cancelled or failed conversions are removed.
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
            for _, pdf, future in converting:
                if future.cancelled() or (future.done() and future.exception() is not None):
                    pdf.unlink(missing_ok=True)

    def _process(
        self,
        case_id: int,
        ws: _Workspace,
        item: _Item,
        plan: _Plan,
        engine: _OcrEngine | None,
        done: set[str],
        counts: _Counts,
        queue: list[_Item],
        tick: _Tick,
    ) -> None:
        ext = item.work.suffix.lower()

        if ext in _ARCHIVE_EXTS:
            item.step = NormalizeStep.UNZIP
            tick(item.step, item.source_path)
            self._unzip(case_id, ws, item, done, counts, queue)
            return

        if ext in _TEXT_EXTS | _OFFICE_TEXT_EXTS:     # images arrive here already converted by ``_run``'s pool
            item.step = NormalizeStep.CONVERT
            tick(item.step, item.source_path)
            pdf = ws.originals / _unique_name(ws.originals, _UNSAFE_NAME_CHARS.sub("_", item.work.stem) + _PDF_EXT)
            _to_pdf(item.work, pdf)
            _move(item.work, ws.converted)
            item.converted = True
            item.work = pdf
            ext = _PDF_EXT

        if ext != _PDF_EXT:
            note = f"unsupported type {ext or '(no extension)'}; no normalized output"
            self._record(case_id, ws, item.source_path, item.sha256, None, NormalizeStep.FLATTEN, _join(item.notes, note), False)
            counts.unsupported += 1
            return

        needs_ocr, note = self._needs_ocr(item, plan)
        if needs_ocr:
            if engine is None:    # an archive member the pre-flight could not foresee: a per-file failure
                raise ToolUnavailableError(_TOOL_TESSERACT)
            item.step = NormalizeStep.OCR
            tick(item.step, item.source_path)
            out = ws.normalized / _unique_name(ws.normalized, item.work.name)
            engine.ocr(item.work, out)
            _move(item.work, ws.scanned)
            self._record(case_id, ws, item.source_path, item.sha256, out, NormalizeStep.OCR, _join(item.notes, note), False)
            counts.ocred += 1
            return

        out = _copy_unique(item.work, ws.normalized)
        step = NormalizeStep.CONVERT if item.converted else NormalizeStep.FLATTEN
        self._record(case_id, ws, item.source_path, item.sha256, out, step, _join(item.notes, note), False)
        if item.converted:
            counts.converted += 1
        else:
            counts.copied += 1

    def _unzip(
        self,
        case_id: int,
        ws: _Workspace,
        item: _Item,
        done: set[str],
        counts: _Counts,
        queue: list[_Item],
    ) -> None:
        members = _extract_archive(item.work, ws.originals)
        _move(item.work, ws.zipped)
        added = 0
        for member in members:
            sha = _sha256(member)
            if sha in done:
                counts.skipped += 1
                continue
            done.add(sha)
            if item.depth + 1 >= _MAX_ARCHIVE_DEPTH and member.suffix.lower() in _ARCHIVE_EXTS:
                note = f"nested deeper than {_MAX_ARCHIVE_DEPTH} archives; not extracted"
                self._record(case_id, ws, str(member), sha, None, NormalizeStep.UNZIP, note, False)
                counts.skipped += 1
                continue
            added += 1
            queue.append(_Item(str(member), sha, member, item.depth + 1, f"extracted from {item.source_path}"))
        note = f"{len(members)} member(s) extracted, {added} new"
        self._record(case_id, ws, item.source_path, item.sha256, None, NormalizeStep.UNZIP, _join(item.notes, note), False)
        counts.extracted += 1

    @staticmethod
    def _needs_ocr(item: _Item, plan: _Plan) -> tuple[bool, str]:
        """Image-derived PDFs always need OCR; text-derived never; a source PDF
        needs it when it has pages but no usable text layer."""
        if item.image_derived:
            return True, ""
        if item.converted:
            return False, ""
        if item.sha256 in plan.pdf_needs_ocr:
            return plan.pdf_needs_ocr[item.sha256], ""
        verdict = _pdf_needs_ocr(item.work, plan.threshold)
        if verdict is None:
            return False, "text layer could not be inspected; copied unchanged"
        return verdict, ""

    # ------------------------------------------------------------------ #
    # Private: storage
    # ------------------------------------------------------------------ #

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _done_hashes(self, case_id: int) -> set[str]:
        rows = self._query(
            "SELECT source_sha256 FROM normalize_manifest WHERE case_id = ? AND failed = 0 AND source_sha256 != ''",
            (case_id,),
        )
        return {row[0] for row in rows}

    def _record(
        self,
        case_id: int,
        ws: _Workspace,
        source_path: str,
        source_sha: str,
        output: Path | None,
        step: NormalizeStep,
        notes: str,
        failed: bool,
    ) -> None:
        """Commit one manifest row, then mirror it to ``manifest.csv``."""
        out_path = str(output) if output else ""
        out_sha = _sha256(output) if output else ""
        recorded = _now()
        try:
            with self._db:
                self._db.execute(
                    f"INSERT INTO normalize_manifest (case_id, {_ROW_COLUMNS}, failed)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (case_id, source_path, source_sha, out_path, out_sha, step.value, recorded.isoformat(), notes, int(failed)),
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        _append_csv(ws.manifest_csv, {
            "OriginalPath": source_path,
            "OriginalFilename": Path(source_path).name,
            "NormalizedFilename": Path(out_path).name if out_path else "",
            "ConversionStep": step.value,
            "SHA256_Original": source_sha,
            "SHA256_Normalized": out_sha,
            "DateProcessed": recorded.isoformat(),
            "Notes": notes,
        })


# --------------------------------------------------------------------------- #
# Private: pre-flight (read-only)
# --------------------------------------------------------------------------- #


def _plan(source: Path, ws: _Workspace, done: set[str], threshold: int, stop: StopCheck | None) -> _Plan:
    plan = _Plan(threshold)
    seen = set(done)
    for path in _walk(source, ws.root):
        _check_stop(stop)
        try:
            size = path.stat().st_size
        except OSError as exc:
            plan.unreadable.append((path, str(exc)))
            continue
        plan.total_bytes += size
        try:
            sha = _sha256(path)
        except StorageError as exc:
            plan.unreadable.append((path, str(exc)))
            plan.completed_bytes += size
            continue
        if sha in seen:
            plan.skipped += 1
            plan.completed_bytes += size
            continue
        seen.add(sha)
        plan.new_files.append((path, sha))
        plan.file_sizes[path] = size
        ext = path.suffix.lower()
        if ext in _SEVENZIP_EXTS:
            plan.needs_7z = True
        if ext in _HEIC_EXTS:
            plan.needs_heif = True
        if ext in _IMAGE_EXTS or (ext in _ARCHIVE_EXTS and _archive_may_need_ocr(path)):
            plan.needs_ocr_tool = True
        elif ext == _PDF_EXT:
            verdict = _pdf_needs_ocr(path, threshold)
            if verdict is not None:
                plan.pdf_needs_ocr[sha] = verdict
                plan.needs_ocr_tool = plan.needs_ocr_tool or verdict
    return plan


def _walk(source: Path, workspace: Path) -> list[Path]:
    """Every regular file under ``source`` except junk and our own workspace."""
    try:
        files = []
        for p in sorted(source.rglob("*")):
            if not p.is_file() or p.is_symlink():
                continue
            if p.name.lower() in _SKIP_NAMES or p.suffix.lower() in _SKIP_EXTS:
                continue
            if p.stem.lower().endswith("_ocr"):
                continue
            if workspace in p.parents:
                continue
            files.append(p)
        return files
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _archive_may_need_ocr(archive: Path) -> bool:
    """Peek at member names: images, PDFs or nested archives inside mean OCR
    may be needed. An archive that cannot be listed is assumed to need it."""
    try:
        if archive.suffix.lower() in _ZIP_EXTS:
            with zipfile.ZipFile(archive) as z:
                names = z.namelist()
        else:
            import py7zr

            with py7zr.SevenZipFile(archive, mode="r") as z:
                names = z.getnames()
    except Exception:  # noqa: BLE001 - extraction will report the real problem later
        return True
    exts = {Path(n).suffix.lower() for n in names}
    return bool(exts & (_IMAGE_EXTS | {_PDF_EXT} | _ARCHIVE_EXTS))


def _pdf_needs_ocr(path: Path, threshold: int) -> bool | None:
    """``True`` when the PDF has pages but fewer than ``threshold`` text
    characters; ``None`` when PyMuPDF cannot open it."""
    try:
        import fitz
    except ImportError:
        return None
    try:
        with fitz.open(path) as doc:
            if doc.page_count == 0:
                return False
            chars = sum(len(page.get_text().strip()) for page in doc)
    except Exception:  # noqa: BLE001 - unparseable PDF: nothing to OCR
        return None
    return chars < threshold


def _check_tools(plan: _Plan) -> _OcrEngine | None:
    """Raise ``ToolUnavailableError`` for anything the plan needs that is
    missing. Returns the OCR engine when OCR will be needed."""
    if not plan.new_files:
        return None
    try:
        import fitz  # noqa: F401
    except ImportError as exc:
        raise ToolUnavailableError(_TOOL_PYMUPDF) from exc
    native_tools = {
        ".docx": ("docx", "python-docx"),
        ".xlsx": ("openpyxl", "openpyxl"),
        ".pptx": ("pptx", "python-pptx"),
    }
    required_native_tools = {
        native_tools[Path(path).suffix.lower()]
        for path, _ in plan.new_files
        if Path(path).suffix.lower() in native_tools
    }
    for module, tool in required_native_tools:
        try:
            __import__(module)
        except ImportError as exc:
            raise ToolUnavailableError(tool) from exc
    if plan.needs_7z:
        try:
            import py7zr  # noqa: F401
        except ImportError as exc:
            raise ToolUnavailableError(_TOOL_PY7ZR) from exc
    if plan.needs_heif:
        try:
            import pillow_heif  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError as exc:
            raise ToolUnavailableError(_TOOL_PILLOW_HEIF) from exc
    if not plan.needs_ocr_tool:
        return None
    _add_tool_dirs_to_path()
    tessdata = _find_tessdata()
    if tessdata is None:
        raise ToolUnavailableError(_TOOL_TESSERACT)
    return _OcrEngine(tessdata)


def _add_tool_dirs_to_path() -> None:
    """Append existing Ghostscript and Tesseract install folders that are not
    already on this process's ``PATH``, so ocrmypdf and the Tesseract lookup
    below find tools whose installer did not register them."""
    current = os.environ.get("PATH", "")
    on_path = {os.path.normcase(p.rstrip("\\/")) for p in current.split(os.pathsep) if p}
    additions = []
    for pattern in _TOOL_DIR_PATTERNS:
        for folder in sorted(glob.glob(pattern)):
            if os.path.isdir(folder) and os.path.normcase(folder) not in on_path:
                on_path.add(os.path.normcase(folder))
                additions.append(folder)
    if additions:
        os.environ["PATH"] = os.pathsep.join([current, *additions]) if current else os.pathsep.join(additions)


def _find_tessdata() -> str | None:
    """Tesseract's language data folder, or ``None`` when Tesseract is absent."""
    try:
        import fitz

        return fitz.get_tessdata()
    except Exception:  # noqa: BLE001 - fitz raises a plain RuntimeError when nothing is found
        pass
    exe = shutil.which("tesseract")
    sibling = str(Path(exe).parent / "tessdata") if exe else ""
    for candidate in (os.environ.get("TESSDATA_PREFIX", ""), sibling):
        if candidate and Path(candidate).is_dir():
            return str(Path(candidate))
    return None


# --------------------------------------------------------------------------- #
# Private: file operations in the workspace
# --------------------------------------------------------------------------- #


def _check_stop(stop: StopCheck | None) -> None:
    if stop and stop():
        raise NormalizeAbortedError()


def _join(*notes: str) -> str:
    return "; ".join(n for n in notes if n)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(_HASH_CHUNK), b""):
                h.update(chunk)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return h.hexdigest()


def _unique_name(folder: Path, name: str) -> str:
    """A filename that does not collide in ``folder`` (``stem_0001.ext``...)."""
    if not (folder / name).exists():
        return name
    stem, ext = Path(name).stem, Path(name).suffix
    n = 1
    while (folder / f"{stem}_{n:04d}{ext}").exists():
        n += 1
    return f"{stem}_{n:04d}{ext}"


def _claim(folder: Path, name: str) -> Path:
    """Reserve a unique name in ``folder`` with an empty placeholder, for an
    output a pool worker writes later."""
    dest = folder / _unique_name(folder, name)
    try:
        dest.touch(exist_ok=False)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return dest


def _copy_unique(src: Path, folder: Path) -> Path:
    dest = folder / _unique_name(folder, src.name)
    try:
        shutil.copy2(src, dest)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return dest


def _move(src: Path, folder: Path) -> Path:
    dest = folder / _unique_name(folder, src.name)
    try:
        shutil.move(str(src), str(dest))
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return dest


def _extract_archive(archive: Path, dest_dir: Path) -> list[Path]:
    """Extract every member flat into ``dest_dir`` by basename (zip-slip safe).
    Junk members are dropped. Raises on a broken archive."""
    extracted: list[Path] = []
    if archive.suffix.lower() in _ZIP_EXTS:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                name = Path(info.filename).name
                if not name or name.lower() in _SKIP_NAMES or Path(name).suffix.lower() in _SKIP_EXTS:
                    continue
                dest = dest_dir / _unique_name(dest_dir, name)
                with z.open(info) as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted.append(dest)
        return extracted
    import py7zr

    staging = dest_dir / _unique_name(dest_dir, f".extract_{archive.stem}")
    staging.mkdir()
    try:
        with py7zr.SevenZipFile(archive, mode="r") as z:
            z.extractall(path=staging)
        for member in sorted(p for p in staging.rglob("*") if p.is_file()):
            if member.name.lower() in _SKIP_NAMES or member.suffix.lower() in _SKIP_EXTS:
                continue
            extracted.append(_move(member, dest_dir))
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return extracted


def _to_pdf(src: Path, dest: Path) -> None:
    """Convert an image, plain text, or native office document to a PDF."""
    ext = src.suffix.lower()
    if ext in _HEIC_EXTS:
        from PIL import Image
        from pillow_heif import register_heif_opener

        register_heif_opener()
        with Image.open(src) as img:
            img.convert("RGB").save(str(dest), "PDF", resolution=_IMAGE_PDF_DPI)
        return
    import fitz

    if ext in _OFFICE_TEXT_EXTS:
        text = _extract_native_text(src)
        with fitz.open(stream=text.encode("utf-8"), filetype="txt") as doc:
            dest.write_bytes(doc.convert_to_pdf())
        return
    with fitz.open(src, filetype="txt" if ext in _TEXT_EXTS else None) as doc:
        dest.write_bytes(doc.convert_to_pdf())


def _extract_native_text(src: Path) -> str:
    """Read text from supported office files without first converting them."""
    ext = src.suffix.lower()
    if ext == ".docx":
        from docx import Document

        document = Document(src)
        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text]
        for table in document.tables:
            parts.extend("\t".join(cell.text for cell in row.cells) for row in table.rows)
        return "\n".join(parts)
    if ext == ".xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(src, read_only=True, data_only=True)
        try:
            parts = []
            for sheet in workbook.worksheets:
                parts.append(sheet.title)
                parts.extend(
                    "\t".join(str(value) for value in row if value is not None)
                    for row in sheet.iter_rows(values_only=True)
                )
            return "\n".join(parts)
        finally:
            workbook.close()
    if ext == ".pptx":
        from pptx import Presentation

        presentation = Presentation(src)
        parts = []
        for slide in presentation.slides:
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text:
                    parts.append(shape.text)
                if shape.has_table:
                    parts.extend(
                        "\t".join(cell.text for cell in row.cells)
                        for row in shape.table.rows
                    )
        return "\n".join(parts)
    if ext == ".eml":
        with src.open("rb") as message_file:
            message = BytesParser(policy=policy.default).parse(message_file)
        headers = [
            f"{name}: {message.get(name, '')}"
            for name in ("From", "To", "Date", "Subject")
            if message.get(name)
        ]
        body = message.get_body(preferencelist=("plain", "html"))
        if body is not None:
            content = body.get_content()
            if body.get_content_subtype() == "html":
                parser = _HTMLTextParser()
                parser.feed(content)
                content = parser.text()
            if content:
                headers.append(content)
        return "\n".join(headers)
    raise ValueError(f"unsupported native text format: {ext}")


class _HTMLTextParser(html.parser.HTMLParser):
    """Collect readable text from an HTML-only email body."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self._parts.append(data.strip())

    def text(self) -> str:
        return "\n".join(self._parts)


def _append_csv(path: Path, row: dict[str, str]) -> None:
    try:
        write_header = not path.exists()
        with path.open("a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
            if write_header:
                w.writeheader()
            w.writerow(row)
    except OSError as exc:
        raise StorageError(str(exc)) from exc


class _OcrEngine:
    """Adds a text layer. ocrmypdf first (deskew, auto-rotate, Tesseract LSTM);
    PyMuPDF's Tesseract binding when ocrmypdf is missing or fails."""

    def __init__(self, tessdata: str) -> None:
        self._tessdata = tessdata

    def ocr(self, src: Path, dest: Path) -> None:
        try:
            import ocrmypdf
        except ImportError:
            ocrmypdf = None
        if ocrmypdf is not None:
            try:
                ocrmypdf.ocr(
                    str(src), str(dest),
                    skip_text=True, deskew=True, rotate_pages=True, optimize=1, progress_bar=False,
                )
                return
            except Exception:  # noqa: BLE001 - missing Ghostscript, bad page, ...: use the fallback
                dest.unlink(missing_ok=True)
        self._ocr_with_fitz(src, dest)

    def _ocr_with_fitz(self, src: Path, dest: Path) -> None:
        import fitz

        with fitz.open(src) as doc, fitz.open() as out:
            for page in doc:
                pix = page.get_pixmap(dpi=_OCR_DPI)
                with _ocr_lock:
                    ocred_bytes = pix.pdfocr_tobytes(tessdata=self._tessdata)
                with fitz.open("pdf", ocred_bytes) as ocred:
                    out.insert_pdf(ocred)
            out.save(str(dest))
