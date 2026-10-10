"""In-memory stand-ins so the UI can be run and tested before any feature
session has delivered a real implementation.

These are *contract-complete*: they pass the same ``tests/test_contract_*``
suite as the production classes, so swapping one for the other is safe.

Pre-seeded account: username ``demo`` / password ``demo1234``.

One documented exception to "no file I/O in src/ui": ``MockFileIntake`` reads
the directory it is pointed at, because the intake contract's *input* is a
tree of originals on disk. It reads only (``pathlib`` + ``hashlib``), confined
to the private helpers at the bottom of this module.
"""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import mimetypes
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from contracts import (
    INTAKE_PHASE_HASH,
    INTAKE_PHASE_OCR_GATE,
    INTAKE_PHASE_WALK,
    TEMPLATE_VARIABLES,
    Case,
    CaseAlreadyExistsError,
    CaseNotFoundError,
    CaseRegistry,
    CaseSettings,
    DataProcessor,
    EmptyInputError,
    FileIntake,
    FileRecord,
    IntakeAbortedError,
    IntakeBatch,
    InvalidCaseNumberError,
    InvalidCredentialsError,
    InvalidSettingsError,
    Medium,
    OcrQualityStatus,
    Phase2Status,
    ProcessingResult,
    Progress,
    ProgressCallback,
    RootNotFoundError,
    Session,
    SessionExpiredError,
    SourceContext,
    StopCheck,
    StorageError,
    UnknownFileError,
    User,
    UserAlreadyExistsError,
    UserAuthenticator,
    WeakPasswordError,
)

MIN_PASSWORD_LENGTH = 8
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demo1234"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MockAuthenticator(UserAuthenticator):
    def __init__(self, session_ttl: timedelta = timedelta(hours=1), seed_demo: bool = True) -> None:
        self._ttl = session_ttl
        self._ids = itertools.count(1)
        self._users: dict[str, tuple[User, str]] = {}  # username -> (user, password)
        self._sessions: dict[str, Session] = {}
        if seed_demo:
            self.register(DEMO_USERNAME, DEMO_PASSWORD)

    def register(self, username: str, password: str) -> User:
        if username in self._users:
            raise UserAlreadyExistsError(username)
        if len(password) < MIN_PASSWORD_LENGTH:
            raise WeakPasswordError()
        user = User(id=next(self._ids), username=username, created_at=_now())
        self._users[username] = (user, password)
        return user

    def login(self, username: str, password: str) -> Session:
        entry = self._users.get(username)
        if entry is None or entry[1] != password:
            raise InvalidCredentialsError()
        session = Session(token=secrets.token_hex(16), user=entry[0], expires_at=_now() + self._ttl)
        self._sessions[session.token] = session
        return session

    def logout(self, session: Session) -> None:
        self._sessions.pop(session.token, None)

    def current_user(self, session: Session) -> User:
        live = self._sessions.get(session.token)
        if live is None or live.expires_at <= _now():
            self._sessions.pop(session.token, None)
            raise SessionExpiredError()
        return live.user


class MockDataProcessor(DataProcessor):
    """Keeps results in memory, keyed by user id.

    Takes the authenticator so it can reject logged-out or expired sessions
    exactly like the production class does.
    """

    def __init__(self, authenticator: UserAuthenticator) -> None:
        self._auth = authenticator
        self._ids = itertools.count(1)
        self._records: dict[int, list[ProcessingResult]] = {}

    def process(self, values: Sequence[float], session: Session) -> ProcessingResult:
        user = self._auth.current_user(session)  # raises SessionExpiredError
        if not values:
            raise EmptyInputError()
        total = float(sum(values))
        result = ProcessingResult(
            record_id=next(self._ids),
            count=len(values),
            total=total,
            mean=total / len(values),
            minimum=float(min(values)),
            maximum=float(max(values)),
            created_at=_now(),
        )
        self._records.setdefault(user.id, []).append(result)
        return result

    def history(self, session: Session, limit: int = 10) -> list[ProcessingResult]:
        user = self._auth.current_user(session)
        return list(reversed(self._records.get(user.id, [])))[:limit]


# --------------------------------------------------------------------------- #
# Cases
# --------------------------------------------------------------------------- #

# year, type letters, sequence, optional 3-digit county code; space/hyphen between parts
_CASE_NO_RE = re.compile(r"^\s*(\d{2})[\s-]*([A-Za-z]{1,4})[\s-]*(\d{1,6})(?:[\s-]*(\d{3}))?\s*$")


class MockCaseRegistry(CaseRegistry):
    def __init__(self, authenticator: UserAuthenticator) -> None:
        self._auth = authenticator
        self._ids = itertools.count(1)
        self._cases: dict[int, Case] = {}
        self._settings: dict[int, CaseSettings] = {}

    def canonical_case_number(self, text: str) -> str:
        m = _CASE_NO_RE.match(text or "")
        if not m:
            raise InvalidCaseNumberError(text)
        year, kind, seq, county = m.groups()
        canonical = f"{year}{kind.upper()}{int(seq):06d}"
        return f"{canonical}-{county}" if county else canonical

    def create_case(self, session: Session, case_number: str) -> Case:
        self._auth.current_user(session)
        canonical = self.canonical_case_number(case_number)
        if any(c.case_number == canonical for c in self._cases.values()):
            raise CaseAlreadyExistsError(canonical)
        case = Case(id=next(self._ids), case_number=canonical, created_at=_now())
        self._cases[case.id] = case
        self._settings[case.id] = CaseSettings(case_no=canonical)
        return case

    def cases(self, session: Session) -> list[Case]:
        self._auth.current_user(session)
        return list(self._cases.values())

    def get_case(self, session: Session, case_id: int) -> Case:
        self._auth.current_user(session)
        try:
            return self._cases[case_id]
        except KeyError:
            raise CaseNotFoundError(case_id) from None

    def settings(self, session: Session, case_id: int) -> CaseSettings:
        self.get_case(session, case_id)
        return self._settings[case_id]

    def update_settings(self, session: Session, case_id: int, settings: CaseSettings) -> CaseSettings:
        self.get_case(session, case_id)
        _validate_settings(settings)
        stored = dataclasses.replace(
            settings, **{name: getattr(settings, name).strip() for name in TEMPLATE_VARIABLES}
        )
        self._settings[case_id] = stored
        return stored


def _validate_settings(s: CaseSettings) -> None:
    if not 0.0 <= s.confidence_threshold <= 1.0:
        raise InvalidSettingsError("confidence_threshold")
    for name in ("ocr_empty_text_threshold", "ocr_low_text_threshold", "ocr_low_text_per_page_threshold"):
        if getattr(s, name) < 0:
            raise InvalidSettingsError(name)
    if s.first_pages_ocr_window < 1:
        raise InvalidSettingsError("first_pages_ocr_window")


# --------------------------------------------------------------------------- #
# File intake
# --------------------------------------------------------------------------- #

_QUEUED_MEDIA = (Medium.PDF_TEXT, Medium.PDF_SCANNED, Medium.TEXT_DOC)


class MockFileIntake(FileIntake):
    """Phase 1 stand-in. Hashes real files; cannot read text, so every
    queued file gets ``ocr_quality_status = NEEDS_REVIEW`` and ``pages = None``.
    """

    def __init__(self, authenticator: UserAuthenticator, cases: CaseRegistry) -> None:
        self._auth = authenticator
        self._cases = cases
        self._file_ids = itertools.count(1)
        self._batch_ids = itertools.count(1)
        # case_id -> (sha256, original_path) -> record
        self._files: dict[int, dict[tuple[str, str], FileRecord]] = {}
        self._batches: dict[int, list[IntakeBatch]] = {}

    def intake(
        self,
        session: Session,
        case_id: int,
        root: str,
        source_context: SourceContext,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> IntakeBatch:
        self._cases.get_case(session, case_id)  # SessionExpiredError, CaseNotFoundError
        root_path = Path(root)
        if not root_path.is_dir():
            raise RootNotFoundError(root)
        started = _now()
        batch_id = f"B{next(self._batch_ids):04d}"
        paths = _walk(root_path)
        total = len(paths)
        if on_progress:
            on_progress(Progress(INTAKE_PHASE_WALK, total, total))

        known = self._files.setdefault(case_id, {})
        new = updated = deferred = ocr_problem = 0
        for i, path in enumerate(paths):
            if stop and stop():
                raise IntakeAbortedError()
            if on_progress:
                on_progress(Progress(INTAKE_PHASE_HASH, i, total, str(path)))
            sha = _sha256(path)
            key = (sha, str(path))
            record = known.get(key)
            if record is not None:
                record = dataclasses.replace(record, last_seen=_now())
                updated += 1
            else:
                if on_progress:
                    on_progress(Progress(INTAKE_PHASE_OCR_GATE, i, total, str(path)))
                medium, mime = _detect_medium(path)
                queued = medium in _QUEUED_MEDIA
                record = FileRecord(
                    file_id=f"F{next(self._file_ids):06d}",
                    case_id=case_id,
                    sha256=sha,
                    intake_date=_now(),
                    last_seen=_now(),
                    original_path=str(path),
                    original_filename=path.name,
                    medium=medium,
                    mime_type=mime,
                    byte_size=_size(path),
                    pages=None,
                    ocr_quality_status=OcrQualityStatus.NEEDS_REVIEW,
                    ocr_char_count_first5pages=None,
                    ocr_chars_per_page_avg=None,
                    needs_reocr=False,
                    source_context=source_context,
                    batch_id=batch_id,
                    phase2_status=Phase2Status.QUEUED if queued else Phase2Status.DEFERRED,
                )
                new += 1
            known[key] = record
            if record.phase2_status is Phase2Status.DEFERRED:
                deferred += 1
            elif record.phase2_status is Phase2Status.OCR_PROBLEM:
                ocr_problem += 1

        batch = IntakeBatch(
            batch_id=batch_id,
            case_id=case_id,
            root=str(root_path.resolve()),
            source_context=source_context,
            started_at=started,
            finished_at=_now(),
            files_seen=total,
            files_new=new,
            files_updated=updated,
            files_deferred=deferred,
            files_ocr_problem=ocr_problem,
        )
        self._batches.setdefault(case_id, []).insert(0, batch)
        return batch

    def files(
        self,
        session: Session,
        case_id: int,
        batch_id: str | None = None,
        limit: int = 100,
    ) -> list[FileRecord]:
        self._cases.get_case(session, case_id)
        rows = sorted(self._files.get(case_id, {}).values(), key=lambda r: r.file_id)
        if batch_id is not None:
            rows = [r for r in rows if r.batch_id == batch_id]
        return rows[:limit]

    def get_file(self, session: Session, case_id: int, file_id: str) -> FileRecord:
        self._cases.get_case(session, case_id)
        for record in self._files.get(case_id, {}).values():
            if record.file_id == file_id:
                return record
        raise UnknownFileError(file_id)

    def batches(self, session: Session, case_id: int) -> list[IntakeBatch]:
        self._cases.get_case(session, case_id)
        return list(self._batches.get(case_id, []))


# --- the only disk reads in src/ui/ ------------------------------------------ #

_EXTENSION_MEDIA: dict[str, Medium] = {
    **dict.fromkeys((".txt", ".md", ".rtf", ".doc", ".docx"), Medium.TEXT_DOC),
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic"), Medium.IMAGE),
    **dict.fromkeys((".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv"), Medium.VIDEO),
    **dict.fromkeys((".mp3", ".m4a", ".wav", ".aac", ".ogg", ".amr", ".flac"), Medium.AUDIO),
    **dict.fromkeys((".csv", ".vcf", ".ics", ".eml", ".msg", ".json"), Medium.NATIVE_EXPORT),
}
_PDF_MAGIC = b"%PDF"
_PDF_TEXT_MARKER = b"/Font"
_PDF_SNIFF_BYTES = 1 << 20


def _walk(root: Path) -> list[Path]:
    try:
        return sorted(p.resolve() for p in root.rglob("*") if p.is_file() and not p.is_symlink())
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    return h.hexdigest()


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError as exc:
        raise StorageError(str(exc)) from exc


def _detect_medium(path: Path) -> tuple[Medium, str]:
    """Extension plus magic bytes. A ``.pdf`` that does not start with ``%PDF``
    is ``UNKNOWN``; a PDF is ``PDF_TEXT`` when a font object appears early."""
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    ext = path.suffix.lower()
    if ext == ".pdf":
        try:
            with path.open("rb") as f:
                head = f.read(_PDF_SNIFF_BYTES)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        if not head.startswith(_PDF_MAGIC):
            return Medium.UNKNOWN, mime
        return (Medium.PDF_TEXT if _PDF_TEXT_MARKER in head else Medium.PDF_SCANNED), mime
    return _EXTENSION_MEDIA.get(ext, Medium.UNKNOWN), mime
