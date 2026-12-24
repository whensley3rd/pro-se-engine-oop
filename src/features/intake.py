"""SQLite-backed implementation of ``contracts.FileIntake`` (Phase 1 + Phase 2 routing).

Content-blind: a row records provenance, hash, medium and the OCR quality
gate, nothing else. The originals tree is only ever opened for reading.
The OCR gate is ported from ``pro-se-litigation-engine/app/matching.py``
(``ocr_quality``) and ``app/classifier.py`` (``extract_first_pages``); its
thresholds come from the case's ``CaseSettings``.
"""

from __future__ import annotations

import hashlib
import mimetypes
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from contracts import (
    MAIL_ORIGINALS_FOLDER,
    INTAKE_PHASE_HASH,
    INTAKE_PHASE_OCR_GATE,
    INTAKE_PHASE_WALK,
    PASS_THROUGH_EXTENSIONS,
    CaseRegistry,
    CaseSettings,
    FileIntake,
    FileRecord,
    IntakeAbortedError,
    IntakeBatch,
    Medium,
    OcrQualityStatus,
    Phase2Status,
    Progress,
    ProgressCallback,
    RootNotFoundError,
    Session,
    SourceContext,
    StopCheck,
    StorageError,
    UnknownFileError,
    UserAuthenticator,
)

_QUEUED_MEDIA = (Medium.PDF_TEXT, Medium.PDF_SCANNED, Medium.TEXT_DOC)
_OCR_PROBLEM_STATUSES = (OcrQualityStatus.EMPTY_TEXT, OcrQualityStatus.OCR_ERROR)

_EXTENSION_MEDIA: dict[str, Medium] = {
    **dict.fromkeys((".txt", ".md", ".rtf", ".doc", *PASS_THROUGH_EXTENSIONS), Medium.TEXT_DOC),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic"), Medium.IMAGE),
    **dict.fromkeys((".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv"), Medium.VIDEO),
    **dict.fromkeys((".mp3", ".m4a", ".wav", ".aac", ".ogg", ".amr", ".flac"), Medium.AUDIO),
    **dict.fromkeys((".csv", ".vcf", ".ics", ".msg", ".json"), Medium.NATIVE_EXPORT),
}
_PDF_MAGIC = b"%PDF"
_PDF_TEXT_MARKER = b"/Font"          # fallback text/scanned signal when the PDF cannot be parsed
_PDF_SNIFF_BYTES = 1 << 20
_HASH_CHUNK = 1 << 16
_SOFT_HYPHEN = "­"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS intake_batches (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id           INTEGER NOT NULL,
    root              TEXT    NOT NULL,
    source_context    TEXT    NOT NULL,
    started_at        TEXT    NOT NULL,
    finished_at       TEXT    NOT NULL,
    files_seen        INTEGER NOT NULL DEFAULT 0,
    files_new         INTEGER NOT NULL DEFAULT 0,
    files_updated     INTEGER NOT NULL DEFAULT 0,
    files_deferred    INTEGER NOT NULL DEFAULT 0,
    files_ocr_problem INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS intake_files (
    id                         INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id                    INTEGER NOT NULL,
    sha256                     TEXT    NOT NULL,
    intake_date                TEXT    NOT NULL,
    last_seen                  TEXT    NOT NULL,
    original_path              TEXT    NOT NULL,
    original_filename          TEXT    NOT NULL,
    medium                     TEXT    NOT NULL,
    mime_type                  TEXT    NOT NULL,
    byte_size                  INTEGER NOT NULL,
    pages                      INTEGER,
    ocr_quality_status         TEXT    NOT NULL,
    ocr_char_count_first5pages INTEGER,
    ocr_chars_per_page_avg     REAL,
    needs_reocr                INTEGER NOT NULL,
    source_context             TEXT    NOT NULL,
    batch_id                   INTEGER NOT NULL REFERENCES intake_batches(id),
    phase2_status              TEXT    NOT NULL,
    notes                      TEXT    NOT NULL DEFAULT '',
    UNIQUE (case_id, sha256, original_path)
);
"""

_INSERT_COLUMNS = (
    "case_id, sha256, intake_date, last_seen, original_path, original_filename, medium, mime_type,"
    " byte_size, pages, ocr_quality_status, ocr_char_count_first5pages, ocr_chars_per_page_avg,"
    " needs_reocr, source_context, batch_id, phase2_status, notes"
)
_FILE_COLUMNS = "id, " + _INSERT_COLUMNS
_BATCH_COLUMNS = (
    "id, case_id, root, source_context, started_at, finished_at, files_seen, files_new, files_updated,"
    " files_deferred, files_ocr_problem"
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _file_id(row_id: int) -> str:
    return f"F{row_id:06d}"


def _batch_id(row_id: int) -> str:
    return f"B{row_id:04d}"


def _parse_id(text: str, prefix: str) -> int | None:
    if not text.startswith(prefix) or not text[len(prefix):].isdigit():
        return None
    return int(text[len(prefix):])


@dataclass(frozen=True)
class _Gate:
    """Result of reading a file's text: the contract's OCR-gate fields."""

    pages: int | None = None
    status: OcrQualityStatus = OcrQualityStatus.NEEDS_REVIEW
    char_count: int | None = None
    per_page_avg: float | None = None

    @property
    def needs_reocr(self) -> bool:
        return self.status in _OCR_PROBLEM_STATUSES


class ProductionFileIntake(FileIntake):
    """Records one ``FileRecord`` per file under a root, on top of SQLite.

    Args:
        db_path: Database file, normally the one the authenticator uses.
        authenticator: Kept for parity with the other features; sessions are
            validated through ``cases.get_case`` before any other check.
        cases: Resolves the case (``CaseNotFoundError``) and supplies the
            OCR-gate thresholds.
    """

    def __init__(self, db_path: str | Path, authenticator: UserAuthenticator, cases: CaseRegistry) -> None:
        self._auth = authenticator
        self._cases = cases
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def intake(
        self,
        session: Session,
        case_id: int,
        root: str,
        source_context: SourceContext,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> IntakeBatch:
        self._cases.get_case(session, case_id)
        settings = self._cases.settings(session, case_id)
        root_path = Path(root)
        if not root_path.is_dir():
            raise RootNotFoundError(root)
        root_text = str(root_path.resolve())
        started = _now()
        batch_row = self._write(
            "INSERT INTO intake_batches (case_id, root, source_context, started_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (case_id, root_text, source_context.value, started.isoformat(), started.isoformat()),
        )
        paths = _walk(root_path)
        total = len(paths)
        _tick(on_progress, INTAKE_PHASE_WALK, total, total)

        counts = {"seen": 0, "new": 0, "updated": 0, "deferred": 0, "ocr_problem": 0}
        try:
            for i, path in enumerate(paths):
                if stop and stop():
                    raise IntakeAbortedError()
                _tick(on_progress, INTAKE_PHASE_HASH, i, total, str(path))
                sha = _sha256(path)
                existing = self._existing(case_id, sha, str(path)) or self._moved(case_id, sha, path)
                if existing is not None:
                    row_id, status = existing
                    self._write("UPDATE intake_files SET last_seen = ? WHERE id = ?", (_now().isoformat(), row_id))
                    counts["updated"] += 1
                else:
                    _tick(on_progress, INTAKE_PHASE_OCR_GATE, i, total, str(path))
                    status = self._record_new(case_id, path, sha, source_context, batch_row, settings)
                    counts["new"] += 1
                counts["seen"] += 1
                if status is Phase2Status.DEFERRED:
                    counts["deferred"] += 1
                elif status is Phase2Status.OCR_PROBLEM:
                    counts["ocr_problem"] += 1
        finally:
            self._finish_batch(batch_row, counts)
        return self._batch(batch_row)

    def files(
        self,
        session: Session,
        case_id: int,
        batch_id: str | None = None,
        limit: int = 100,
    ) -> list[FileRecord]:
        self._cases.get_case(session, case_id)
        sql = f"SELECT {_FILE_COLUMNS} FROM intake_files WHERE case_id = ?"
        params: list = [case_id]
        if batch_id is not None:
            batch_row = _parse_id(batch_id, "B")
            if batch_row is None:
                return []
            sql += " AND batch_id = ?"
            params.append(batch_row)
        sql += " ORDER BY id LIMIT ?"
        params.append(limit)
        return [self._record(row) for row in self._query(sql, tuple(params))]

    def get_file(self, session: Session, case_id: int, file_id: str) -> FileRecord:
        self._cases.get_case(session, case_id)
        row_id = _parse_id(file_id, "F")
        rows = [] if row_id is None else self._query(
            f"SELECT {_FILE_COLUMNS} FROM intake_files WHERE id = ? AND case_id = ?", (row_id, case_id)
        )
        if not rows:
            raise UnknownFileError(file_id)
        return self._record(rows[0])

    def batches(self, session: Session, case_id: int) -> list[IntakeBatch]:
        self._cases.get_case(session, case_id)
        rows = self._query(f"SELECT {_BATCH_COLUMNS} FROM intake_batches WHERE case_id = ? ORDER BY id DESC", (case_id,))
        return [self._batch_from_row(row) for row in rows]

    # ------------------------------------------------------------------ #
    # Private: storage
    # ------------------------------------------------------------------ #

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _write(self, sql: str, params: tuple) -> int:
        try:
            with self._db:
                return int(self._db.execute(sql, params).lastrowid)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _existing(self, case_id: int, sha: str, path: str) -> tuple[int, Phase2Status] | None:
        rows = self._query(
            "SELECT id, phase2_status FROM intake_files WHERE case_id = ? AND sha256 = ? AND original_path = ?",
            (case_id, sha, path),
        )
        return (int(rows[0][0]), Phase2Status(rows[0][1])) if rows else None

    def _moved(self, case_id: int, sha: str, path: Path) -> tuple[int, Phase2Status] | None:
        """The record of the same content whose file is gone from where it was:
        the file was moved or renamed, so it keeps its id. The old path is
        kept in ``notes``. A copy whose original still exists is a new record."""
        rows = self._query(
            "SELECT id, phase2_status, original_path, notes FROM intake_files WHERE case_id = ? AND sha256 = ? ORDER BY id",
            (case_id, sha),
        )
        for row_id, status, old_path, notes in rows:
            if Path(old_path).exists():
                continue
            history = f"{notes}\nmoved from {old_path}".strip()
            self._write(
                "UPDATE intake_files SET original_path = ?, original_filename = ?, notes = ? WHERE id = ?",
                (str(path), path.name, history, row_id),
            )
            return int(row_id), Phase2Status(status)
        return None

    def _record_new(
        self,
        case_id: int,
        path: Path,
        sha: str,
        source_context: SourceContext,
        batch_row: int,
        settings: CaseSettings,
    ) -> Phase2Status:
        medium, mime, gate = _inspect(path, settings)
        if medium not in _QUEUED_MEDIA or path.parent.name == MAIL_ORIGINALS_FOLDER:
            status = Phase2Status.DEFERRED
        elif gate.status in _OCR_PROBLEM_STATUSES:
            status = Phase2Status.OCR_PROBLEM
        else:
            status = Phase2Status.QUEUED
        now = _now().isoformat()
        self._write(
            f"INSERT INTO intake_files ({_INSERT_COLUMNS})"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                case_id, sha, now, now, str(path), path.name, medium.value, mime, _size(path),
                gate.pages, gate.status.value, gate.char_count, gate.per_page_avg, int(gate.needs_reocr),
                source_context.value, batch_row, status.value, "",
            ),
        )
        return status

    def _finish_batch(self, batch_row: int, counts: dict[str, int]) -> None:
        self._write(
            "UPDATE intake_batches SET finished_at = ?, files_seen = ?, files_new = ?, files_updated = ?,"
            " files_deferred = ?, files_ocr_problem = ? WHERE id = ?",
            (
                _now().isoformat(), counts["seen"], counts["new"], counts["updated"],
                counts["deferred"], counts["ocr_problem"], batch_row,
            ),
        )

    def _batch(self, batch_row: int) -> IntakeBatch:
        rows = self._query(f"SELECT {_BATCH_COLUMNS} FROM intake_batches WHERE id = ?", (batch_row,))
        return self._batch_from_row(rows[0])

    @staticmethod
    def _batch_from_row(row: tuple) -> IntakeBatch:
        (row_id, case_id, root, source, started, finished, seen, new, updated, deferred, ocr_problem) = row
        return IntakeBatch(
            batch_id=_batch_id(int(row_id)),
            case_id=int(case_id),
            root=root,
            source_context=SourceContext(source),
            started_at=datetime.fromisoformat(started),
            finished_at=datetime.fromisoformat(finished),
            files_seen=seen,
            files_new=new,
            files_updated=updated,
            files_deferred=deferred,
            files_ocr_problem=ocr_problem,
        )

    @staticmethod
    def _record(row: tuple) -> FileRecord:
        (
            row_id, case_id, sha, intake_date, last_seen, path, name, medium, mime, size, pages, ocr_status,
            chars, avg, needs_reocr, source, batch_row, phase2, notes,
        ) = row
        return FileRecord(
            file_id=_file_id(int(row_id)),
            case_id=int(case_id),
            sha256=sha,
            intake_date=datetime.fromisoformat(intake_date),
            last_seen=datetime.fromisoformat(last_seen),
            original_path=path,
            original_filename=name,
            medium=Medium(medium),
            mime_type=mime,
            byte_size=size,
            pages=pages,
            ocr_quality_status=OcrQualityStatus(ocr_status),
            ocr_char_count_first5pages=chars,
            ocr_chars_per_page_avg=avg,
            needs_reocr=bool(needs_reocr),
            source_context=SourceContext(source),
            batch_id=_batch_id(int(batch_row)),
            phase2_status=Phase2Status(phase2),
            notes=notes,
        )


# --------------------------------------------------------------------------- #
# Private: reading the originals (read-only)
# --------------------------------------------------------------------------- #


def _tick(on_progress: ProgressCallback | None, phase: str, done: int, total: int, current: str = "") -> None:
    if on_progress:
        on_progress(Progress(phase, done, total, current))


def _walk(root: Path) -> list[Path]:
    try:
        return sorted(p.resolve() for p in root.rglob("*") if p.is_file() and not p.is_symlink())
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(_HASH_CHUNK), b""):
                h.update(chunk)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return h.hexdigest()


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _inspect(path: Path, settings: CaseSettings) -> tuple[Medium, str, _Gate]:
    """Medium from extension plus magic bytes. The OCR gate runs on PDFs only
    (SCANNER section 9: "For each PDF"); every other medium records no gate
    fields, which the contract reads as ``NEEDS_REVIEW``."""
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    ext = path.suffix.lower()
    if ext == ".pdf":
        return _inspect_pdf(path, mime, settings)
    return _EXTENSION_MEDIA.get(ext, Medium.UNKNOWN), mime, _Gate()


def _inspect_pdf(path: Path, mime: str, settings: CaseSettings) -> tuple[Medium, str, _Gate]:
    try:
        with path.open("rb") as f:
            head = f.read(_PDF_SNIFF_BYTES)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    if not head.startswith(_PDF_MAGIC):
        return Medium.UNKNOWN, mime, _Gate()
    pages, total_pages, failed = _first_pdf_pages(path, settings.first_pages_ocr_window)
    if failed is None:   # no PDF reader installed: cannot judge text, say so
        medium = Medium.PDF_TEXT if _PDF_TEXT_MARKER in head else Medium.PDF_SCANNED
        return medium, mime, _Gate()
    gate = _gate(pages, settings, failed, total_pages)
    if failed:
        medium = Medium.PDF_TEXT if _PDF_TEXT_MARKER in head else Medium.PDF_SCANNED
    else:
        medium = Medium.PDF_TEXT if gate.char_count else Medium.PDF_SCANNED
    return medium, mime, gate


def _first_pdf_pages(path: Path, window: int) -> tuple[list[str], int | None, bool | None]:
    """(normalized text of the first ``window`` pages, page count, extraction failed).
    ``failed`` is ``None`` when no PDF reader is installed."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return [], None, None
    try:
        with fitz.open(path) as doc:
            total = doc.page_count
            return [_normalize(doc[i].get_text()) for i in range(min(window, total))], total, False
    except Exception:  # noqa: BLE001 - any parser failure is an OCR_ERROR, not a crash
        return [], None, True


def _normalize(raw: str) -> str:
    """Soft hyphens and end-of-line hyphenation removed, whitespace collapsed."""
    return " ".join((raw or "").replace(_SOFT_HYPHEN, "").replace("-\n", "").split())


def _gate(pages: list[str], settings: CaseSettings, failed: bool, total_pages: int | None) -> _Gate:
    """SCANNER_OPERATING_RULES section 9, thresholds from the case settings."""
    total = sum(len(p) for p in pages)
    avg = round(total / max(1, len(pages)), 1)
    if failed:
        return _Gate(pages=total_pages, status=OcrQualityStatus.OCR_ERROR, char_count=0, per_page_avg=0.0)
    if total < settings.ocr_empty_text_threshold:
        status = OcrQualityStatus.EMPTY_TEXT
    elif total < settings.ocr_low_text_threshold or avg < settings.ocr_low_text_per_page_threshold:
        status = OcrQualityStatus.LOW_TEXT
    else:
        status = OcrQualityStatus.OK
    return _Gate(pages=total_pages, status=status, char_count=total, per_page_avg=avg)
