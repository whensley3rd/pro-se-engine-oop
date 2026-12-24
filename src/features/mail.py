"""Gmail-backed implementation of ``contracts.MailImporter``.

Ported from ``pro-se-litigation-engine/app/gmail_intake.py`` (OAuth, search,
message to PDF, import). Two things were deliberately left behind:

* No classification happens at import. The original seeded the scan cache
  with a detected document type for every attachment; here an imported file
  is just a file in the case workspace, classified later by the classifier.
* Nothing is logged. The original logged refresh failures, which can carry
  token details; this module never prints or logs credentials or tokens.

The class talks to the mailbox only through ``_MailTransport``. The Gmail
transport is the production one; the contract tests drive the importer
through a fake transport (see ``tests/mail_helpers.py``). Everything the
importer owns (the ledger, dedup, naming, the body PDF, progress, stop) is
therefore exercised by the contract tests, and only the Gmail wire format
lives behind the transport boundary.
"""

from __future__ import annotations

import base64
import html
import json
import re
import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from contracts import (
    MAIL_ORIGINALS_FOLDER,
    MAIL_PHASE_FETCH,
    MAIL_PHASE_WRITE,
    CaseRegistry,
    CredentialsNotFoundError,
    Direction,
    ImportAbortedError,
    ImportedMessage,
    ImportReport,
    LastMailSearch,
    MailAccount,
    MailAuthError,
    MailError,
    MailImporter,
    MailQuery,
    MailSummary,
    MailTransportError,
    NotConnectedError,
    Progress,
    ProgressCallback,
    RootNotFoundError,
    Session,
    StopCheck,
    StorageError,
    UserAuthenticator,
)

_SCOPES = ("https://www.googleapis.com/auth/gmail.readonly",)
_DEFAULT_TOKEN_DIR = ".pro-se-litigation-engine"
_DEFAULT_TOKEN_NAME = "gmail_token.json"
_DEFAULT_MAX_RESULTS = 500   # ``MailQuery.max_results == 0``
_PAGE_SIZE = 100
_METADATA_HEADERS = ("From", "To", "Subject", "Date")
_MAX_BODY_LINES = 600
_MAX_LINE_CHARS = 190
_MAX_CELL_CHARS = 500
_SUBJECT_STEM_CHARS = 60
_UNIQUE_SUFFIX_LIMIT = 9999
_AUTH_HTTP_STATUSES = (401, 403)

from core.fsname import ILLEGAL as _UNSAFE_NAME_CHARS
_HTML_TAG = re.compile(r"<[^>]+>")
_ADDRESS_SPLIT = re.compile(r"[,\s]+")
_LOOSE_DATE = re.compile(r"(\d{1,2})\s+(\w{3})\s+(\d{4})")
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}

# year, type letters, sequence, optional 3-digit county code; any space/hyphen between parts
# (the same grammar ``ProductionCaseRegistry.canonical_case_number`` accepts)
from core.case_no import CASE_NO_RE as _CASE_NO_RE
_CASE_NO_SEPARATORS = ("", "-", " ")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS mail_imports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id     INTEGER NOT NULL,
    message_id  TEXT    NOT NULL,
    thread_id   TEXT    NOT NULL,
    subject     TEXT    NOT NULL,
    from_addr   TEXT    NOT NULL,
    to_addr     TEXT    NOT NULL,
    sent_at     TEXT,
    direction   TEXT    NOT NULL,
    imported_at TEXT    NOT NULL,
    files_json  TEXT    NOT NULL,
    UNIQUE (case_id, message_id)
);
CREATE TABLE IF NOT EXISTS mail_last_search (
    case_id     INTEGER PRIMARY KEY,
    query_json  TEXT    NOT NULL,
    searched_at TEXT    NOT NULL
);
"""
_IMPORT_COLUMNS = "message_id, thread_id, subject, from_addr, to_addr, sent_at, direction, imported_at, files_json"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tick(on_progress: ProgressCallback | None, phase: str, done: int, total: int, current: str = "") -> None:
    if on_progress:
        on_progress(Progress(phase, done, total, current))


# --------------------------------------------------------------------------- #
# Transport boundary (private: the mailbox wire format stays behind it)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _SearchTerms:
    """A ``MailQuery`` resolved to literal terms. Groups are AND-ed; the
    items inside a group are OR-ed. ``phrases`` are the renderings of the
    case number; ``addresses`` match From or To."""

    phrases: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    addresses: tuple[str, ...] = ()
    after: date | None = None
    before: date | None = None
    max_results: int = _DEFAULT_MAX_RESULTS


@dataclass(frozen=True)
class _Attachment:
    name: str
    attachment_id: str


@dataclass(frozen=True)
class _MessageHead:
    """Headers only. ``sent_at`` is timezone-aware in the header's own offset
    (the importer converts to UTC) or ``None`` when the Date header is
    missing or unreadable."""

    message_id: str
    thread_id: str
    subject: str
    from_addr: str
    to_addr: str
    date_header: str
    sent_at: datetime | None
    attachment_count: int


@dataclass(frozen=True)
class _Message:
    head: _MessageHead
    body: str
    attachments: tuple[_Attachment, ...]


class _MailTransport(ABC):
    """What the importer needs from a mailbox. Implementations raise only
    ``contracts`` mail exceptions."""

    @abstractmethod
    def connect(self, credentials_path: Path) -> str:
        """Authenticate read-only and return the account's email address.

        Raises:
            CredentialsNotFoundError: ``credentials_path`` is not a usable client file.
            MailAuthError: Consent refused or token rejected.
            MailTransportError: The mailbox could not be reached.
        """

    @abstractmethod
    def disconnect(self) -> None:
        """Forget the cached token. Idempotent."""

    @abstractmethod
    def search(self, terms: _SearchTerms) -> list[str]:
        """Ids of at most ``terms.max_results`` matching messages.

        Raises:
            MailTransportError: The mailbox failed.
        """

    @abstractmethod
    def head(self, message_id: str) -> _MessageHead:
        """Headers of one message.

        Raises:
            MailTransportError: The mailbox failed or the id is unknown.
        """

    @abstractmethod
    def fetch(self, message_id: str) -> _Message:
        """Headers, body text and attachment references of one message.

        Raises:
            MailTransportError: The mailbox failed or the id is unknown.
        """

    @abstractmethod
    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        """Raw bytes of one attachment.

        Raises:
            MailTransportError: The mailbox failed or the id is unknown.
        """

    @abstractmethod
    def original(self, message_id: str) -> bytes:
        """The whole message as RFC 822 bytes, headers included.

        Raises:
            MailTransportError: The mailbox failed or the id is unknown.
        """


# --------------------------------------------------------------------------- #
# The importer
# --------------------------------------------------------------------------- #


class _RenderError(Exception):
    """The body PDF could not be produced; the message is reported as failed."""


class ProductionMailImporter(MailImporter):
    """Imports mailbox messages into a case workspace, with a SQLite ledger.

    Args:
        db_path: Database file, normally the one the authenticator uses.
        authenticator: Validates every session before any other check.
        cases: Resolves the case (``CaseNotFoundError``).
        transport: The mailbox. ``None`` means Gmail, with its token cached
            under ``token_path`` (default ``~/.pro-se-litigation-engine/``).
        token_path: Where the Gmail transport caches its token. Ignored when
            a ``transport`` is supplied.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        transport: _MailTransport | None = None,
        token_path: str | Path | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._transport: _MailTransport = transport if transport is not None else _GmailTransport(token_path)
        self._account: MailAccount | None = None
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def connect(self, session: Session, credentials_path: str) -> MailAccount:
        self._auth.current_user(session)
        path = Path(credentials_path)
        if not path.is_file():
            raise CredentialsNotFoundError(credentials_path)
        email = self._transport.connect(path)
        self._account = MailAccount(email=email, connected_at=_now())
        return self._account

    def disconnect(self, session: Session) -> None:
        self._auth.current_user(session)
        self._account = None
        self._transport.disconnect()

    def account(self, session: Session) -> MailAccount:
        self._auth.current_user(session)
        return self._require_connected()

    def search(self, session: Session, case_id: int, query: MailQuery) -> list[MailSummary]:
        self._auth.current_user(session)
        account = self._require_connected()
        self._cases.get_case(session, case_id)
        ids = self._transport.search(_terms(query))
        self._prune_missing_imports(case_id)
        already = self._imported_ids(case_id)
        rows = [_summary(self._transport.head(mid), account.email, mid in already) for mid in ids]
        rows.sort(key=_newest_first)
        self._write(
            "INSERT OR REPLACE INTO mail_last_search (case_id, query_json, searched_at) VALUES (?, ?, ?)",
            (case_id, _query_to_json(query), _now().isoformat()),
        )
        return rows

    def import_messages(
        self,
        session: Session,
        case_id: int,
        message_ids: Sequence[str],
        dest_folder: str,
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> ImportReport:
        self._auth.current_user(session)
        account = self._require_connected()
        self._cases.get_case(session, case_id)
        dest = Path(dest_folder)
        if not dest.is_dir():
            raise RootNotFoundError(dest_folder)
        dest = dest.resolve()
        started = _now()
        ids = list(message_ids)
        total = len(ids)
        imported = skipped = 0
        failed: list[str] = []
        done = self._imported_ids(case_id)
        for i, message_id in enumerate(ids):
            if stop and stop():
                raise ImportAbortedError()
            _tick(on_progress, MAIL_PHASE_FETCH, i, total, message_id)
            if message_id in done:
                skipped += 1
                continue
            try:
                message = self._transport.fetch(message_id)
                _tick(on_progress, MAIL_PHASE_WRITE, i, total, message_id)
                record = self._write_message(message, dest, account.email)
            except (MailError, OSError, _RenderError):
                failed.append(message_id)
                continue
            self._record(case_id, record, replace_partial=True)
            done.add(message_id)
            imported += 1
        _tick(on_progress, MAIL_PHASE_WRITE, total, total)
        return ImportReport(
            case_id=case_id,
            dest_folder=str(dest),
            started_at=started,
            finished_at=_now(),
            imported=imported,
            skipped=skipped,
            failed=tuple(failed),
        )

    def imported(self, session: Session, case_id: int) -> list[ImportedMessage]:
        self._cases.get_case(session, case_id)
        self._prune_missing_imports(case_id)
        rows = self._query(f"SELECT {_IMPORT_COLUMNS} FROM mail_imports WHERE case_id = ? ORDER BY id", (case_id,))
        return [_imported_from_row(row) for row in rows]

    def prune_missing(self, session: Session, case_id: int) -> int:
        self._cases.get_case(session, case_id)
        rows = self._query("SELECT id, files_json FROM mail_imports WHERE case_id = ?", (case_id,))
        gone = [(row_id,) for row_id, files_json in rows if not any(Path(f).exists() for f in _visible(json.loads(files_json)))]
        if gone:
            try:
                with self._db:
                    self._db.executemany("DELETE FROM mail_imports WHERE id = ?", gone)
            except sqlite3.Error as exc:
                raise StorageError(str(exc)) from exc
        return len(gone)

    def last_search(self, session: Session, case_id: int) -> LastMailSearch | None:
        self._cases.get_case(session, case_id)
        rows = self._query("SELECT query_json, searched_at FROM mail_last_search WHERE case_id = ?", (case_id,))
        if not rows:
            return None
        query_json, searched_at = rows[0]
        return LastMailSearch(query=_query_from_json(query_json), searched_at=datetime.fromisoformat(searched_at))

    # ------------------------------------------------------------------ #
    # Private: state and storage
    # ------------------------------------------------------------------ #

    def _require_connected(self) -> MailAccount:
        if self._account is None:
            raise NotConnectedError()
        return self._account

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _write(self, sql: str, params: tuple) -> None:
        try:
            with self._db:
                self._db.execute(sql, params)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _imported_ids(self, case_id: int) -> set[str]:
        """Messages whose imported files are all still on disk.

        A record with only some files left stays in the ledger (``prune_missing``
        keeps it) but is not counted as imported, so it shows as new and can be
        imported again to restore the missing files.
        """
        rows = self._query("SELECT message_id, files_json FROM mail_imports WHERE case_id = ?", (case_id,))
        return {mid for mid, files_json in rows if all(Path(f).is_file() for f in json.loads(files_json))}

    def _prune_missing_imports(self, case_id: int) -> None:
        rows = self._query("SELECT id, files_json FROM mail_imports WHERE case_id = ?", (case_id,))
        for record_id, files_json in rows:
            files = _visible(json.loads(files_json))
            if not files or all(not Path(path).is_file() for path in files):
                self._write("DELETE FROM mail_imports WHERE case_id = ? AND id = ?", (case_id, record_id))

    def _record(self, case_id: int, m: ImportedMessage, replace_partial: bool = False) -> None:
        """Insert the ledger row; optionally swap out an earlier partial record for the message.

        The swap is one transaction, and the old record's surviving files are removed only after
        it commits, so a storage failure never costs files that are still tracked.
        """
        sql = f"INSERT INTO mail_imports (case_id, {_IMPORT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        params = (
            case_id, m.message_id, m.thread_id, m.subject, m.from_addr, m.to_addr,
            m.sent_at.isoformat() if m.sent_at else None, m.direction.value, m.imported_at.isoformat(),
            json.dumps(list(m.files)),
        )
        if not replace_partial:
            self._write(sql, params)
            return
        old = [
            path
            for (files_json,) in self._query(
                "SELECT files_json FROM mail_imports WHERE case_id = ? AND message_id = ?", (case_id, m.message_id)
            )
            for path in json.loads(files_json)
        ]
        try:
            with self._db:
                self._db.execute("DELETE FROM mail_imports WHERE case_id = ? AND message_id = ?", (case_id, m.message_id))
                self._db.execute(sql, params)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        for path in old:
            if path not in m.files:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass  # best-effort: the replacement is already committed, a stuck leftover must not fail it

    # ------------------------------------------------------------------ #
    # Private: writing one message into the workspace
    # ------------------------------------------------------------------ #

    def _write_message(self, message: _Message, dest: Path, user_email: str) -> ImportedMessage:
        """Body PDF, one file per attachment, then the original. All or nothing: if
        anything fails, the files written so far are removed so the message
        can be retried (it gets no ledger row)."""
        head = message.head
        direction = _direction(head.from_addr, user_email)
        imported_at = _now()
        prefix = (head.sent_at or imported_at).strftime("%Y-%m-%d")
        label = "Outbound" if direction is Direction.OUTBOUND else "Inbound"
        safe_subject = " ".join(_UNSAFE_NAME_CHARS.sub(" ", head.subject).split())[:_SUBJECT_STEM_CHARS].strip()
        stem = " ".join(part for part in (prefix, "Email", label, safe_subject) if part)

        written: list[Path] = []
        try:
            body_path = dest / _unique_name(dest, f"{stem}.pdf")
            body_path.write_bytes(_message_pdf(message, direction))
            written.append(body_path)
            for att in message.attachments:
                data = self._transport.attachment(head.message_id, att.attachment_id)
                safe_name = _UNSAFE_NAME_CHARS.sub("_", att.name)
                path = dest / _unique_name(dest, f"{prefix} Attachment {safe_name}")
                path.write_bytes(data)
                written.append(path)
            raw = self._transport.original(head.message_id)
            originals = dest / MAIL_ORIGINALS_FOLDER
            originals.mkdir(exist_ok=True)
            path = originals / _unique_name(originals, f"{stem}.eml")
            path.write_bytes(raw)
            written.append(path)
        except Exception:
            for path in written:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass   # best effort: the message is reported as failed either way
            raise
        return ImportedMessage(
            message_id=head.message_id,
            thread_id=head.thread_id,
            subject=head.subject,
            from_addr=head.from_addr,
            to_addr=head.to_addr,
            sent_at=_utc(head.sent_at),
            direction=direction,
            imported_at=imported_at,
            files=tuple(str(p) for p in written),
        )


# --------------------------------------------------------------------------- #
# Private: pure helpers shared by the importer and the transports
# --------------------------------------------------------------------------- #


def _case_no_variants(text: str) -> tuple[str, ...]:
    """Every rendering of an NC case number, canonical form first
    (``20CVD006144-590``, ``20-CVD-006144-590``, ``20CVD6144``, ...). Text
    that is not a case number comes back as a single item so it can be
    searched as typed; empty text gives no items."""
    m = _CASE_NO_RE.match(text or "")
    if not m:
        stripped = (text or "").strip()
        return (stripped,) if stripped else ()
    year, kind, seq_text, county = m.groups()
    kind, seq = kind.upper(), int(seq_text)
    out: list[str] = []
    for with_county in ((True, False) if county else (False,)):
        for pad in (True, False):
            for sep in _CASE_NO_SEPARATORS:
                rendered = f"{year}{sep}{kind}{sep}{seq:06d}" if pad else f"{year}{sep}{kind}{sep}{seq}"
                if with_county:
                    rendered += f"-{county}"
                if rendered not in out:
                    out.append(rendered)
    return tuple(out)


def _terms(query: MailQuery) -> _SearchTerms:
    return _SearchTerms(
        phrases=_case_no_variants(query.case_number),
        keywords=tuple(k.strip() for k in query.keywords if k.strip()),
        addresses=tuple(a for a in _ADDRESS_SPLIT.split(query.correspondent.strip()) if a),
        after=query.after,
        before=query.before,
        max_results=query.max_results if query.max_results > 0 else _DEFAULT_MAX_RESULTS,
    )


def _direction(from_addr: str, user_email: str) -> Direction:
    if user_email and user_email.lower() in from_addr.lower():
        return Direction.OUTBOUND
    return Direction.INBOUND


def _utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _summary(head: _MessageHead, user_email: str, already: bool) -> MailSummary:
    return MailSummary(
        message_id=head.message_id,
        thread_id=head.thread_id,
        subject=head.subject,
        from_addr=head.from_addr,
        to_addr=head.to_addr,
        sent_at=_utc(head.sent_at),
        direction=_direction(head.from_addr, user_email),
        attachment_count=head.attachment_count,
        imported=already,
    )


def _newest_first(row: MailSummary) -> tuple[int, float]:
    """Sort key: dated messages newest first, undated ones last."""
    return (1, 0.0) if row.sent_at is None else (0, -row.sent_at.timestamp())


def _imported_from_row(row: tuple) -> ImportedMessage:
    message_id, thread_id, subject, from_addr, to_addr, sent_at, direction, imported_at, files_json = row
    return ImportedMessage(
        message_id=message_id,
        thread_id=thread_id,
        subject=subject,
        from_addr=from_addr,
        to_addr=to_addr,
        sent_at=datetime.fromisoformat(sent_at) if sent_at else None,
        direction=Direction(direction),
        imported_at=datetime.fromisoformat(imported_at),
        files=tuple(json.loads(files_json)),
    )


def _query_to_json(query: MailQuery) -> str:
    return json.dumps({
        "case_number": query.case_number,
        "keywords": list(query.keywords),
        "correspondent": query.correspondent,
        "after": query.after.isoformat() if query.after else None,
        "before": query.before.isoformat() if query.before else None,
        "max_results": query.max_results,
    })


def _query_from_json(text: str) -> MailQuery:
    data = json.loads(text)
    return MailQuery(
        case_number=data["case_number"],
        keywords=tuple(data["keywords"]),
        correspondent=data["correspondent"],
        after=date.fromisoformat(data["after"]) if data["after"] else None,
        before=date.fromisoformat(data["before"]) if data["before"] else None,
        max_results=data["max_results"],
    )


def _visible(files: Sequence[str]) -> list[str]:
    """The body PDF and attachments. The preserved original does not keep an
    import record alive: deleting the others lets the message be imported again."""
    return [f for f in files if Path(f).parent.name != MAIL_ORIGINALS_FOLDER]


def _unique_name(folder: Path, name: str) -> str:
    if not (folder / name).exists():
        return name
    stem, ext = Path(name).stem, Path(name).suffix
    for n in range(1, _UNIQUE_SUFFIX_LIMIT):
        candidate = f"{stem}_{n:04d}{ext}"
        if not (folder / candidate).exists():
            return candidate
    return name


def _parse_date(text: str) -> datetime | None:
    """The Date header as an aware datetime in its own offset. A header with
    no usable zone is taken as UTC; an unreadable header gives ``None``."""
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        m = _LOOSE_DATE.search(text)
        if not m:
            return None
        month = _MONTHS.get(m.group(2).lower())
        if month is None:
            return None
        try:
            parsed = datetime(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# Private: email -> PDF (fpdf2, as in the original)
# --------------------------------------------------------------------------- #


def _message_pdf(message: _Message, direction: Direction) -> bytes:
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise _RenderError(str(exc)) from exc
    head = message.head
    try:
        pdf = FPDF()
        pdf.set_margins(15, 15, 15)
        pdf.add_page()
        width = pdf.w - pdf.l_margin - pdf.r_margin
        pdf.set_font("Helvetica", "B", 11)
        _cell(pdf, width, 7, f"{direction.value.upper()} EMAIL RECORD")
        pdf.ln(3)
        pdf.set_font("Helvetica", "", 10)
        for label, value in (("From", head.from_addr), ("To", head.to_addr), ("Date", head.date_header), ("Subject", head.subject)):
            if value:
                _cell(pdf, width, 5, f"{label}: {value}")
        pdf.ln(4)
        pdf.set_draw_color(180, 180, 180)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(4)
        pdf.set_font("Courier", "", 9)
        for line in (message.body or "(no body)").splitlines()[:_MAX_BODY_LINES]:
            while len(line) > _MAX_LINE_CHARS:
                _cell(pdf, width, 4, line[:_MAX_LINE_CHARS])
                line = line[_MAX_LINE_CHARS:]
            _cell(pdf, width, 4, line)
        return bytes(pdf.output())
    except Exception as exc:  # noqa: BLE001 - third-party renderer; the message is reported as failed
        raise _RenderError(str(exc)) from exc


def _cell(pdf: Any, width: float, height: float, text: str) -> None:
    """One wrapped paragraph, the next one starting at the left margin below
    it (fpdf2 2.8 otherwise continues to the right of the previous cell and
    runs off the page). The core fonts are Latin-1; anything else is
    replaced, as in the original."""
    from fpdf.enums import XPos, YPos

    safe = str(text).encode("latin-1", errors="replace").decode("latin-1")[:_MAX_CELL_CHARS]
    pdf.multi_cell(width, height, safe, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


# --------------------------------------------------------------------------- #
# Private: the Gmail wire format
# --------------------------------------------------------------------------- #


def _render_query(terms: _SearchTerms) -> str:
    """Gmail search syntax. A single phrase is passed as typed (it may be
    free text the user entered as a case number); several are an OR group."""
    parts: list[str] = []
    if len(terms.phrases) > 1:
        parts.append("(" + " OR ".join(f'"{p}"' for p in terms.phrases) + ")")
    elif terms.phrases:
        parts.append(terms.phrases[0])
    if terms.keywords:
        quoted = [f'"{k}"' if any(ch.isspace() for ch in k) else k for k in terms.keywords]
        parts.append("(" + " OR ".join(quoted) + ")" if len(quoted) > 1 else quoted[0])
    if terms.addresses:
        parts.append("(" + " OR ".join(f"from:{a} OR to:{a}" for a in terms.addresses) + ")")
    if terms.after:
        parts.append("after:" + terms.after.strftime("%Y/%m/%d"))
    if terms.before:
        parts.append("before:" + terms.before.strftime("%Y/%m/%d"))
    return " ".join(parts)


def _get_header(headers: list[dict], name: str) -> str:
    wanted = name.lower()
    for h in headers:
        if str(h.get("name", "")).lower() == wanted:
            return str(h.get("value", ""))
    return ""


def _decode_b64(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
    except ValueError:   # binascii.Error is a ValueError
        return ""


def _extract_text(payload: dict) -> str:
    """Plain text of the body: ``text/plain`` preferred, HTML stripped otherwise."""
    mime = payload.get("mimeType", "")
    parts = payload.get("parts", []) or []
    if mime == "text/plain":
        return _decode_b64(payload.get("body", {}).get("data", ""))
    if mime == "text/html":
        return html.unescape(_HTML_TAG.sub("", _decode_b64(payload.get("body", {}).get("data", ""))))
    for p in parts:
        if p.get("mimeType") == "text/plain":
            return _decode_b64(p.get("body", {}).get("data", ""))
    for p in parts:
        text = _extract_text(p)
        if text.strip():
            return text
    return ""


def _list_attachments(payload: dict) -> tuple[_Attachment, ...]:
    """Every part with a filename and an attachment id, depth first. Inline
    parts without a filename are not attachments."""
    out: list[_Attachment] = []
    for part in payload.get("parts", []) or []:
        name = str(part.get("filename", "")).strip()
        att_id = str(part.get("body", {}).get("attachmentId", ""))
        if name and att_id:
            out.append(_Attachment(name=name, attachment_id=att_id))
        if part.get("parts"):
            out.extend(_list_attachments(part))
    return tuple(out)


def _head_from_resource(message_id: str, resource: dict) -> _MessageHead:
    payload = resource.get("payload", {}) or {}
    headers = payload.get("headers", []) or []
    date_header = _get_header(headers, "Date")
    return _MessageHead(
        message_id=message_id,
        thread_id=str(resource.get("threadId", "")),
        subject=_get_header(headers, "Subject"),
        from_addr=_get_header(headers, "From"),
        to_addr=_get_header(headers, "To"),
        date_header=date_header,
        sent_at=_parse_date(date_header),
        attachment_count=len(_list_attachments(payload)),
    )


def _message_from_resource(message_id: str, resource: dict) -> _Message:
    payload = resource.get("payload", {}) or {}
    return _Message(
        head=_head_from_resource(message_id, resource),
        body=_extract_text(payload),
        attachments=_list_attachments(payload),
    )


class _GmailTransport(_MailTransport):
    """Gmail over the Google API client, read-only scope.

    The Google libraries are imported lazily so the rest of the application
    runs without them. Every failure surfaces as a ``contracts`` mail
    exception; nothing about the token is ever logged or returned.
    """

    def __init__(self, token_path: str | Path | None = None) -> None:
        self._token_path = Path(token_path) if token_path else Path.home() / _DEFAULT_TOKEN_DIR / _DEFAULT_TOKEN_NAME
        self._service: Any = None

    # -- _MailTransport ------------------------------------------------- #

    def connect(self, credentials_path: Path) -> str:
        try:
            from google.auth.exceptions import RefreshError, TransportError
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise MailTransportError(f"Google client libraries are not installed: {exc.name}") from exc

        creds = None
        if self._token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(self._token_path), list(_SCOPES))
            except (ValueError, OSError):   # unreadable cache: sign in again
                creds = None
                self._forget_token()
        if creds is not None and not creds.valid and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                # e.g. 'deleted_client': the issuing OAuth client is gone, so the
                # token can never work again. Drop it and sign in anew.
                creds = None
                self._forget_token()
            except TransportError as exc:
                raise MailTransportError(str(exc)) from exc
        if creds is None or not creds.valid:
            creds = self._consent(credentials_path, InstalledAppFlow)
            self._cache_token(creds.to_json())

        self._service = self._call(lambda: build("gmail", "v1", credentials=creds, cache_discovery=False))
        profile = self._call(lambda: self._service.users().getProfile(userId="me").execute())
        email = str(profile.get("emailAddress", "")).strip()
        if not email:
            raise MailTransportError("the mailbox did not report an account address")
        return email

    def disconnect(self) -> None:
        self._service = None
        self._forget_token()

    def search(self, terms: _SearchTerms) -> list[str]:
        service = self._require_service()
        query = _render_query(terms)
        ids: list[str] = []
        page_token = None
        while True:
            kwargs: dict[str, Any] = {"userId": "me", "maxResults": max(1, min(_PAGE_SIZE, terms.max_results - len(ids)))}
            if query:
                kwargs["q"] = query
            if page_token:
                kwargs["pageToken"] = page_token
            resp = self._call(lambda: service.users().messages().list(**kwargs).execute())
            batch = resp.get("messages", []) or []
            ids.extend(str(m["id"]) for m in batch if m.get("id"))
            page_token = resp.get("nextPageToken")
            if not page_token or not batch or len(ids) >= terms.max_results:
                break
        return ids[: terms.max_results]

    def head(self, message_id: str) -> _MessageHead:
        service = self._require_service()
        resource = self._call(
            lambda: service.users().messages().get(
                userId="me", id=message_id, format="metadata", metadataHeaders=list(_METADATA_HEADERS)
            ).execute()
        )
        return _head_from_resource(message_id, resource)

    def fetch(self, message_id: str) -> _Message:
        service = self._require_service()
        resource = self._call(lambda: service.users().messages().get(userId="me", id=message_id, format="full").execute())
        return _message_from_resource(message_id, resource)

    def original(self, message_id: str) -> bytes:
        service = self._require_service()
        resource = self._call(lambda: service.users().messages().get(userId="me", id=message_id, format="raw").execute())
        try:
            return base64.urlsafe_b64decode(str(resource["raw"]) + "==")
        except (KeyError, ValueError) as exc:
            raise MailTransportError(f"message {message_id} has no readable original") from exc

    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        service = self._require_service()
        raw = self._call(
            lambda: service.users().messages().attachments().get(userId="me", messageId=message_id, id=attachment_id).execute()
        )
        try:
            return base64.urlsafe_b64decode(str(raw["data"]) + "==")
        except (KeyError, ValueError) as exc:
            raise MailTransportError(f"attachment {attachment_id} of {message_id} is unreadable") from exc

    # -- private -------------------------------------------------------- #

    def _require_service(self) -> Any:
        if self._service is None:
            raise MailTransportError("not connected to the mailbox")
        return self._service

    def _forget_token(self) -> None:
        try:
            self._token_path.unlink(missing_ok=True)
        except OSError as exc:
            raise MailTransportError(f"could not remove the cached token: {exc.strerror}") from exc

    def _cache_token(self, token_json: str) -> None:
        try:
            self._token_path.parent.mkdir(parents=True, exist_ok=True)
            self._token_path.write_text(token_json, encoding="utf-8")
        except OSError as exc:
            raise MailTransportError(f"could not cache the token: {exc.strerror}") from exc

    @staticmethod
    def _consent(credentials_path: Path, flow_class: Any) -> Any:
        """Run the installed-app consent flow in the user's browser."""
        from google.auth.exceptions import GoogleAuthError
        from oauthlib.oauth2 import OAuth2Error

        try:
            flow = flow_class.from_client_secrets_file(str(credentials_path), list(_SCOPES))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise CredentialsNotFoundError(str(credentials_path)) from exc
        try:
            return flow.run_local_server(port=0, open_browser=True)
        except (OAuth2Error, GoogleAuthError, Warning) as exc:
            raise MailAuthError(type(exc).__name__) from exc
        except OSError as exc:
            raise MailTransportError(str(exc)) from exc

    @staticmethod
    def _call(request: Callable[[], Any]) -> Any:
        """Execute one API call, mapping client failures onto the contract."""
        from google.auth.exceptions import GoogleAuthError, RefreshError, TransportError
        from googleapiclient.errors import Error as ApiClientError, HttpError

        # The discovery client sends requests through httplib2, whose network
        # failures are neither OSError nor googleapiclient errors.
        transport_errors: tuple[type[BaseException], ...] = (ApiClientError, OSError)
        try:
            from httplib2 import HttpLib2Error
        except ImportError:
            pass
        else:
            transport_errors += (HttpLib2Error,)

        try:
            return request()
        except HttpError as exc:
            status = getattr(exc.resp, "status", None)
            if status in _AUTH_HTTP_STATUSES:
                raise MailAuthError(f"the mailbox refused the request ({status})") from exc
            raise MailTransportError(f"the mailbox returned an error ({status})") from exc
        except RefreshError as exc:
            raise MailAuthError("the mailbox rejected the token") from exc
        except TransportError as exc:
            raise MailTransportError(str(exc)) from exc
        except GoogleAuthError as exc:
            raise MailAuthError(type(exc).__name__) from exc
        except transport_errors as exc:
            raise MailTransportError(str(exc)) from exc
