"""Original-document persistence and validation, independent of portal DOM/Tk."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import mimetypes
import os
import random
import re
import csv
import time
import uuid
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from contracts import (
    DOCKET_PHASE_DOCUMENT, BrowserUnavailableError, FilingDiscoveryIssue,
    FilingDocumentResult, FilingDownloadReport, FilingDownloadStatus as Status,
    CaptchaUnsolvedError, IncompleteCollectionError, PortalError, Progress, SearchAbortedError, StorageError,
)

_log = logging.getLogger(__name__)

# The original engine's case tree and catalog (pro-se-litigation-engine
# app/filestore.py FOLDER_MAP and CSV_FIELDS), so both engines' output merges.
CASE_FILE_INDEX = "Case File Index.csv"
_INDEX_FIELDS = (
    "CaseNumber", "County", "Caption", "Category", "EventDate", "EventIndex",
    "Description", "CreatedDateTime", "JudicialOfficer", "FilingParty",
    "DownloadedDateTime", "SourceUrl", "LocalPath", "SHA256",
)
_EVENTS_DIR = "Case Events"
_HEARINGS_DIR = "Hearings/Notices & Orders"


@dataclass(frozen=True)
class _PortalDocument:
    identity: str
    filename: str
    token: str
    url: str = ""
    unavailable: str = ""
    title: str = ""            # "YYYY-MM-DD <event name>", or "" when the row could not be read
    section: str = ""          # "#hearings" files under Hearings/Notices & Orders
    event_date: str = ""       # the portal's own m/d/yyyy text; the rest feed Case File Index.csv
    event_index: str = ""
    created: str = ""
    filed_by: str = ""
    officer: str = ""
    viewer_url: str = ""       # the DisplayDoc address built from page data; tried before the click


@dataclass(frozen=True)
class _DocumentPayload:
    data: bytes
    filename: str = ""
    content_type: str = "application/octet-stream"
    expected_size: int | None = None


class _UnavailableDocument(PortalError):
    pass


def _stop(check: Callable | None) -> None:
    if check and check():
        raise SearchAbortedError()


_BINARY_SIGNATURES = (
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",  # OLE compound file: .msg, .doc, .xls
    b"%PDF-", b"PK\x03\x04", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF8", b"II*\x00", b"MM\x00*",
)


def _validate_document(payload: _DocumentPayload) -> None:
    data = payload.data
    if not data or payload.expected_size is not None and len(data) != payload.expected_size:
        raise PortalError("document_response_incomplete")
    head = data[:8192].lstrip(b"\xef\xbb\xbf\x00 \t\r\n").lower()
    # A file with a binary signature is not an HTML error page even when its text mentions
    # <html> (an Outlook .msg attachment holds the email body inside it).
    binary = data.startswith(_BINARY_SIGNATURES)
    if "html" in payload.content_type.lower() or (not binary and re.search(
            br"<(?:!doctype\s+html|html|head|body|script|form)\b", head)):
        raise PortalError("document_response_html")
    if data.startswith(b"%PDF-"):
        if b"%%EOF" not in data[-2048:]:
            raise PortalError("document_pdf_incomplete")
        try:
            import fitz
            with fitz.open(stream=data, filetype="pdf") as pdf:
                if pdf.page_count < 1:
                    raise ValueError("no pages")
        except Exception as exc:
            raise PortalError("document_pdf_invalid") from exc
    elif "pdf" in payload.content_type.lower() or payload.filename.lower().endswith(".pdf"):
        raise PortalError("document_pdf_signature")
    elif data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if archive.testzip():
                    raise ValueError("invalid CRC")
        except Exception as exc:
            raise PortalError("document_archive_incomplete") from exc
    elif head.startswith((b'{"error', b'{"message', b'{"status')):
        raise PortalError("document_response_error")
    elif head.startswith((b"access denied", b"unauthorized", b"forbidden", b"internal server error")):
        raise PortalError("document_response_error")


def _event_title(date: str, kind: str, description: str) -> str:
    """'YYYY-MM-DD <type> - <description>' from a portal event row, or ''."""
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", date.strip())
    kind, description = " ".join(kind.split()), " ".join(description.split())
    if not match or not kind:
        return ""
    month, day, year = match.groups()
    if description.lower().startswith(kind.lower()):
        label = description
    else:
        label = f"{kind} - {description}" if description else kind
    return f"{year}-{int(month):02d}-{int(day):02d} {label}"


def _case_title(title: str, case_number: str) -> str:
    """'YYYY-MM-DD Case No. <case> <event name>' from an event title, or ''."""
    if not title:
        return ""
    return f"{title[:10]} Case No. {case_number} {title[11:]}"


def _subdir(document: _PortalDocument) -> str:
    return _HEARINGS_DIR if document.section == "#hearings" else _EVENTS_DIR


def _safe_stem(stem: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem)[:150].strip(" .")
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", stem):
        stem = "_" + stem
    return stem


def _filename(original: str, title: str, content_type: str) -> str:
    name = original.replace("\\", "/").split("/")[-1]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "Document"
    suffix = Path(name).suffix[:16]
    if not suffix:
        suffix = mimetypes.guess_extension(content_type.split(";", 1)[0]) or ".bin"
    stem = name[:-len(Path(name).suffix)] if Path(name).suffix else name
    return f"{_safe_stem(title) or _safe_stem(stem) or 'Document'}{suffix}"


def _publish(source: Path, folder: Path, filename: str) -> Path:
    """Move source to folder/filename without overwriting; collisions get ' vNN'."""
    target = folder / filename
    version = 1
    while True:
        try:
            if os.name == "nt":
                os.rename(source, target)  # Windows rename refuses existing files
            else:
                os.link(source, target)  # atomic publication, refuses existing files
                source.unlink()
            return target
        except FileExistsError:
            version += 1
            target = folder / f"{Path(filename).stem} v{version:02d}{Path(filename).suffix}"


class _CaseFileStore:
    """One case's manifest, OS-released lock, and no-overwrite atomic files."""

    def __init__(self, folder: Path, case_number: str):
        self.folder = folder
        self.case_number = case_number
        self.path = folder / ".prose-case-files.json"
        self.lock_file: Any = None
        self.manifest: dict = {}
        self._previous = b""

    def __enter__(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if self.folder.is_symlink() or self.path.is_symlink():
                raise StorageError("case_files_symlink")
            lock_path = self.folder / ".prose-case-files.lock"
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
                os.write(fd, b"PROSE_CASE_FILES_LOCK_V1\n")
                os.close(fd)
            except FileExistsError:
                pass
            self.lock_file = lock_path.open("r+b")
            if self.lock_file.read() != b"PROSE_CASE_FILES_LOCK_V1\n":
                raise StorageError("foreign_manifest_lock")
            self.lock_file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._previous = self.path.read_bytes() if self.path.exists() else b""
            if self.path.exists():
                self.manifest = json.loads(self._previous)
                if (not isinstance(self.manifest, dict) or self.manifest.get("schema") != "prose.case-files/1" or
                        self.manifest.get("case_number") != self.case_number or
                        not isinstance(self.manifest.get("documents"), dict)):
                    raise StorageError("foreign_or_invalid_manifest")
            else:
                self.manifest = {"schema": "prose.case-files/1", "case_number": self.case_number, "documents": {}}
            return self
        except (OSError, ValueError, StorageError) as exc:
            if self.lock_file:
                self.lock_file.close()
            raise StorageError(f"case_file_manifest:{exc}") from exc

    def __exit__(self, *args):
        self.lock_file.close()  # OS releases the lock even after a process crash.

    def verified(self, identity: str) -> dict | None:
        entry = self.manifest["documents"].get(identity)
        if not isinstance(entry, dict) or entry.get("status") != Status.SAVED.value:
            return None
        target = self._inside(entry.get("saved_filename", ""))
        if target is None or target.is_symlink():
            return None
        try:
            data = target.read_bytes()
            if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                return None
            _validate_document(_DocumentPayload(data, entry["original_filename"], entry.get("content_type", "application/octet-stream")))
        except (OSError, KeyError, PortalError):
            return None
        return entry

    def _inside(self, name: str) -> Path | None:
        """``name`` as a file under this case folder: relative, '/'-separated,
        at most two folders deep, no '..'. Anything else is not ours."""
        path = PurePosixPath(name)
        if (not name or "\\" in name or path.is_absolute() or len(path.parts) > 3
                or any(part in ("", ".", "..") for part in path.parts)):
            return None
        return self.folder.joinpath(*path.parts)

    def rename(self, document: _PortalDocument, entry: dict) -> dict:
        """Move a verified file saved under an older name to its event name."""
        title = _case_title(document.title, self.case_number)
        if not title:
            return entry
        current = entry["saved_filename"]
        subdir = _subdir(document)
        wanted = _filename(entry["original_filename"], title, entry.get("content_type", "application/octet-stream"))
        stem, suffix = Path(wanted).stem, Path(wanted).suffix
        if re.fullmatch(re.escape(f"{subdir}/{stem}") + r"(?: v\d{2,})?" + re.escape(suffix), current):
            return entry
        try:
            (self.folder / subdir).mkdir(parents=True, exist_ok=True)
            target = _publish(self.folder.joinpath(*PurePosixPath(current).parts), self.folder / subdir, wanted)
        except OSError as exc:
            raise StorageError(f"document_rename:{exc}") from exc
        entry = {**entry, "saved_filename": f"{subdir}/{target.name}", "indexed": False}
        self.record(document.identity, entry)
        return entry

    def record(self, identity: str, entry: dict) -> None:
        self.manifest["documents"][identity] = entry
        self._flush()

    def discovery(self, status: str, issues=(), observed: int = 0) -> None:
        now = datetime.now(timezone.utc).isoformat()
        previous = self.manifest.get("discovery", {})
        self.manifest["discovery"] = {
            "status": status, "started_at": now if status == "running" else previous.get("started_at", now),
            "finished_at": None if status == "running" else now,
            "documents_observed": observed, "issues": [asdict(issue) for issue in issues],
        }
        self._flush()

    def _flush(self) -> None:
        current = self.path.read_bytes() if self.path.exists() else b""
        if current != self._previous:
            raise StorageError("manifest_changed_externally")
        data = json.dumps(self.manifest, ensure_ascii=False, indent=2).encode("utf-8")
        temp = self.folder / f".prose-{uuid.uuid4().hex}.part"
        try:
            with temp.open("xb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp, self.path)  # only the validated, app-owned manifest
            self._previous = data
        except OSError as exc:
            raise StorageError(f"manifest_write:{exc}") from exc
        finally:
            temp.unlink(missing_ok=True)  # this invocation's own staging file

    def save(self, document: _PortalDocument, payload: _DocumentPayload, stop: Callable | None) -> dict:
        _validate_document(payload)
        original = payload.filename or document.filename
        filename = _filename(original, _case_title(document.title, self.case_number), payload.content_type)
        subdir = _subdir(document)
        folder = self.folder / subdir
        staging = folder / f".prose-{uuid.uuid4().hex}.part"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with staging.open("xb") as output:
                for start in range(0, len(payload.data), 65536):
                    _stop(stop)
                    output.write(payload.data[start:start + 65536])
                output.flush()
                os.fsync(output.fileno())
            _stop(stop)
            target = _publish(staging, folder, filename)
            entry = {"status": Status.SAVED.value, "original_filename": original,
                     "saved_filename": f"{subdir}/{target.name}", "size": len(payload.data),
                     "sha256": hashlib.sha256(payload.data).hexdigest(), "content_type": payload.content_type,
                     "indexed": False}
            self.record(document.identity, entry)
            return entry
        except OSError as exc:
            raise StorageError(f"document_save:{exc}") from exc
        finally:
            staging.unlink(missing_ok=True)


class _CaseFileIndex:
    """``Case File Index.csv`` in the download folder: one appended row per
    file saved or moved, header written once."""

    def __init__(self, path: Path):
        self.path = path

    def append(self, row: dict) -> None:
        try:
            new = not self.path.exists() or self.path.stat().st_size == 0
            # utf-8-sig writes the BOM only at the start of the file, so Excel
            # reads it as UTF-8 and later appends never repeat it.
            with self.path.open("a", newline="", encoding="utf-8-sig") as output:
                writer = csv.DictWriter(output, fieldnames=_INDEX_FIELDS, extrasaction="ignore")
                if new:
                    writer.writeheader()
                writer.writerow({field: row.get(field, "") for field in _INDEX_FIELDS})
        except OSError as exc:
            raise StorageError(f"case_file_index:{exc}") from exc


@dataclass(frozen=True)
class _CaseInfo:
    """What the search result list says about a case, for the index."""

    county: str = ""
    caption: str = ""
    source_url: str = ""


class _FilingBatch:
    def __init__(self, index: _CaseFileIndex | None = None):
        self.results: dict[tuple[str, str], FilingDocumentResult] = {}
        self.issues: list[FilingDiscoveryIssue] = []
        self.pagination_error: IncompleteCollectionError | None = None
        self.index = index

    @staticmethod
    def _index_row(case_number: str, case: _CaseInfo, category: str, path: Path, sha256: str, **event) -> dict:
        return {"CaseNumber": case_number, "County": case.county, "Caption": case.caption, "Category": category,
                "DownloadedDateTime": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "SourceUrl": case.source_url, "LocalPath": str(path), "SHA256": sha256, **event}

    def index_docket(self, case_number: str, case: _CaseInfo, path: Path, sha256: str) -> None:
        """Catalog a docket PDF just saved. A failed write is a discovery issue."""
        if self.index is None:
            return
        try:
            self.index.append(self._index_row(case_number, case, "Docket", path, sha256,
                                              Description="Register of Actions"))
        except StorageError as exc:
            self.issues.append(FilingDiscoveryIssue(case_number, str(exc), "index"))

    def _index_document(self, store: _CaseFileStore, case: _CaseInfo, doc: _PortalDocument, entry: dict) -> dict:
        """Catalog a saved or moved document once; retried on later runs until it succeeds."""
        if self.index is None or entry.get("indexed", True):
            return entry
        self.index.append(self._index_row(
            store.case_number, case, "Hearing" if doc.section == "#hearings" else "Case Event",
            store.folder.joinpath(*PurePosixPath(entry["saved_filename"]).parts), entry["sha256"],
            EventDate=doc.event_date, EventIndex=doc.event_index,
            Description=doc.title[11:] if doc.title else entry.get("original_filename", doc.filename),
            CreatedDateTime=doc.created, JudicialOfficer=doc.officer, FilingParty=doc.filed_by))
        entry = {**entry, "indexed": True}
        store.record(doc.identity, entry)
        return entry

    def process(self, portal: Any, case_number: str, folder: Path, on_progress=None, stop=None,
                case: _CaseInfo = _CaseInfo()) -> None:
        seen = set()
        first_issue = len(self.issues)
        try:
            with _CaseFileStore(folder, case_number) as store:
                store.discovery("running")
                try:
                    self._collect_case(portal, store, case_number, folder, seen, on_progress, stop, case)
                except IncompleteCollectionError as exc:
                    _log.exception("Document discovery for case %s was incomplete", case_number)
                    self.pagination_error = self.pagination_error or exc
                    self.issues.append(FilingDiscoveryIssue(case_number, exc.reason, exc.scope, exc.page, exc.diagnostics))
                except (SearchAbortedError, CaptchaUnsolvedError) as exc:
                    issue = FilingDiscoveryIssue(case_number, "cancelled" if isinstance(exc, SearchAbortedError) else "captcha_unsolved", "documents")
                    self.issues.append(issue)
                    store.discovery("cancelled" if isinstance(exc, SearchAbortedError) else "incomplete",
                                    self.issues[first_issue:], len(seen))
                    raise
                except (PortalError, StorageError, BrowserUnavailableError, OSError) as exc:
                    _log.exception("Document discovery failed for case %s", case_number)
                    self.issues.append(FilingDiscoveryIssue(case_number, str(exc), "documents"))
                except Exception as exc:
                    _log.exception("Document discovery failed for case %s", case_number)
                    issue = FilingDiscoveryIssue(case_number, f"{type(exc).__name__}:{exc}", "documents")
                    self.issues.append(issue)
                    store.discovery("incomplete", self.issues[first_issue:], len(seen))
                    raise
                failed = any(d.case_number == case_number and d.status is Status.FAILED for d in self.results.values())
                store.discovery("incomplete" if len(self.issues) > first_issue or failed else "complete",
                                self.issues[first_issue:], len(seen))
        except (StorageError, OSError) as exc:
            _log.exception("Document storage failed for case %s", case_number)
            self.issues.append(FilingDiscoveryIssue(case_number, str(exc), "documents"))

    # A whole case in flight at once; the saves themselves stay one at a time. Verified live
    # 2026-10-20 on 20CVD006144-590: 47 documents at once, 46 PDFs, 1 server timeout, no WAF block.
    PREFETCH_WORKERS = 50
    # Random gap between plain-HTTP request starts, so a case is not one burst (same live run).
    PREFETCH_STAGGER_S = (0.3, 1.5)

    def _stagger(self, stop):
        """Wait a random PREFETCH_STAGGER_S before the next request starts; cancellable."""
        deadline = time.monotonic() + random.uniform(*self.PREFETCH_STAGGER_S)
        while True:
            _stop(stop)
            left = deadline - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(left, 0.1))

    def _collect_case(self, portal, store, case_number, folder, seen, on_progress, stop, case):
        failed_once: list = []
        fetch = getattr(portal, "fetch_http", None)
        resync = getattr(portal, "refresh_http", None) if fetch else None
        if resync:
            resync()
        pool = ThreadPoolExecutor(max_workers=self.PREFETCH_WORKERS) if fetch else None
        inflight: deque = deque()
        submitted = 0

        def settle(limit):
            """Handle finished prefetches, oldest first, until at most `limit` are still in flight."""
            while inflight and (len(inflight) > limit or inflight[0][1].done()):
                doc, future = inflight.popleft()
                try:
                    handle(doc, prefetched=future.result())
                except SearchAbortedError:
                    raise
                except Exception:
                    _log.exception("Prefetched document download failed for %s; retrying in browser", doc.filename)
                    handle(doc)  # a miss here is the serial path's job: retries, the tab, the click
                    # Whatever cleared the portal's bot check left the browser with fresh cookies;
                    # give the worker threads the same ones so they stop being blocked.
                    if resync:
                        resync()

        def handle(doc, retry=False, prefetched=None):
            _stop(stop)
            status = Status.FAILED
            entry: dict = {}
            error = ""
            try:
                entry = store.verified(doc.identity) or {}
                if entry:
                    entry = store.rename(doc, entry)
                    status = Status.PRESENT
                elif doc.unavailable:
                    status, error = Status.UNAVAILABLE, doc.unavailable
                else:
                    payload = prefetched or portal.download_document(doc, stop)
                    entry = store.save(doc, payload, stop)
                    status = Status.SAVED
            except _UnavailableDocument as exc:
                status, error = Status.UNAVAILABLE, str(exc)
            except (PortalError, StorageError, OSError) as exc:
                _log.exception("Document %s failed for case %s", doc.filename, case_number)
                error = str(exc)
            if entry and status in (Status.SAVED, Status.PRESENT):
                try:
                    entry = self._index_document(store, case, doc, entry)
                except StorageError as exc:  # the file is saved; only its catalog row is missing
                    self.issues.append(FilingDiscoveryIssue(case_number, str(exc), "index"))
            if status in (Status.UNAVAILABLE, Status.FAILED):
                store.record(doc.identity, {"status": status.value, "original_filename": doc.filename,
                                            "saved_filename": "", "size": 0, "sha256": "", "error": error})
            self.results[(case_number, doc.identity)] = FilingDocumentResult(
                case_number, doc.identity, entry.get("original_filename", doc.filename), status,
                str(folder / entry["saved_filename"]) if entry.get("saved_filename") else "",
                entry.get("size", 0), entry.get("sha256", ""), error,
            )
            if status is Status.FAILED and not retry:
                failed_once.append(doc)

        try:
            for doc in portal.iter_documents(case_number, on_progress, stop):
                _stop(stop)
                if not doc.identity:
                    raise PortalError("missing_stable_document_identity")
                if doc.identity in seen:
                    continue
                seen.add(doc.identity)
                if on_progress:
                    on_progress(Progress(DOCKET_PHASE_DOCUMENT, len(self.results), 0, f"{case_number}: {doc.filename}"))
                if pool and doc.viewer_url and not doc.unavailable and not store.verified(doc.identity):
                    if submitted:
                        self._stagger(stop)
                    submitted += 1
                    inflight.append((doc, pool.submit(fetch, doc.viewer_url, doc.filename)))
                    settle(self.PREFETCH_WORKERS - 1)
                else:
                    settle(0)  # keep the saves in order with the documents handled directly
                    handle(doc)
            settle(0)
        finally:
            if pool:
                pool.shutdown(wait=True)
        # A transient block (the portal's bot check) should not leave a filing
        # behind: try each failed one once more now that the case is done.
        for doc in failed_once:
            _stop(stop)
            handle(doc, retry=True)

    def report(self, collection_complete: bool = True) -> FilingDownloadReport:
        docs = tuple(self.results.values())
        counts = {status: sum(d.status is status for d in docs) for status in Status}
        return FilingDownloadReport(
            discovered=len(docs), saved=counts[Status.SAVED], already_present=counts[Status.PRESENT],
            unavailable=counts[Status.UNAVAILABLE], failed=counts[Status.FAILED],
            complete=collection_complete and not self.issues and not counts[Status.FAILED],
            documents=docs, issues=tuple(self.issues),
        )
