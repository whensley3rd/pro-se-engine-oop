"""A case's documents from the portal's own JSON service: no page, no pager, no tab.

The Register of Actions page fills itself from CaseEvents('<case key>'). The key is the
``id`` in a search row's address (the page only redirects ?id=K to #/K). One request,
with the browser's session cookies, returns every event with its documents and their
encrypted ids (checked live 2026-10-19: Bannon 65 events / 65 documents in 2 s, Lee 147
events / 150 documents in 3 s). Identities, titles and catalog fields are built to equal
what the page scraper saved, so a rerun over an existing folder finds the same documents.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from datetime import datetime
from urllib.parse import parse_qs, urlparse

from contracts import PortalError
from src.features._docket_documents import _identity, _viewer_url
from src.features._docket_files import _PortalDocument, _event_title

_SERVICE = "/app/RegisterOfActionsService/"
_PAGE = 500


def case_key(data_url: str) -> str:
    key = (parse_qs(urlparse(data_url).query).get("id") or [""])[0]
    if not key:
        raise PortalError("case_key_missing")
    return key


def _get_json(session, url: str) -> dict:
    response = session.get(url, timeout=45)
    if response.status_code != 200:
        raise PortalError(f"case_json_http_{response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise PortalError("case_json_not_json") from exc


def fetch_case_events(session, origin: str, key: str) -> list[dict]:
    """Every event of the case, paged until the portal's own Count is reached."""
    base = f"{origin}{_SERVICE}CaseEvents('{key}')?mode=portalembed&$top={_PAGE}&$skip="
    events: list[dict] = []
    while True:
        page = _get_json(session, base + str(len(events)))
        batch = page.get("Events") or []
        events.extend(batch)
        if not batch or len(events) >= int(page.get("Count") or 0):
            break
    if len(events) != int(page.get("Count") or 0):
        raise PortalError("case_events_count_mismatch")
    return events


def has_hearings(session, origin: str, key: str) -> bool:
    """Hearings and minutes carry their own documents, which only the page path reads."""
    page = _get_json(session, f"{origin}{_SERVICE}Hearings('{key}')?mode=portalembed&$top=1&$skip=0")
    return bool(int(page.get("Count") or 0) or page.get("Hearings") or page.get("MinutesEvents"))


def _ids(value, path: str = "", out: dict | None = None, seen: set | None = None) -> dict:
    """The page scraper's ids(): stable document/event id fields, never encrypted ones."""
    out = {} if out is None else out
    seen = set() if seen is None else seen
    if not isinstance(value, (dict, list)) or id(value) in seen:
        return out
    seen.add(id(value))
    items = list(value.items()) if isinstance(value, dict) else [(str(i), v) for i, v in enumerate(value)]
    for key, item in sorted(items, key=lambda kv: kv[0]):
        if key.startswith("$") or re.search(r"url|token|session|expire|signature|encrypted", key, re.I):
            continue
        here = f"{path}.{key}" if path else key
        if (re.search(r"id$|key$", key, re.I) and re.search(r"doc|attach|file|event", here, re.I)
                and isinstance(item, (str, int, float)) and not isinstance(item, bool) and str(item)):
            out[here] = item
        elif isinstance(item, (dict, list)) and len(here.split(".")) < 6:
            _ids(item, here, out, seen)
    return out


def _created(stamp: str) -> str:
    """'10/15/2026 13:48:08:877' -> '10/15/2026 1:48 PM', as the page prints it."""
    try:
        moment = datetime.strptime(stamp.rsplit(":", 1)[0], "%m/%d/%Y %H:%M:%S")
    except ValueError:
        return ""
    return f"{moment:%m/%d/%Y} {moment.hour % 12 or 12}:{moment:%M} {'AM' if moment.hour < 12 else 'PM'}"


def _current(doc: dict) -> dict:
    versions = doc.get("DocumentVersions") or []
    return next((v for v in versions if v.get("IsCurrentVersion")), doc.get("DocumentVersion") or {})


def _viewer_parts(doc: dict, version: dict, event: dict) -> dict | None:
    """The pieces the portal's click handler turns into the DisplayDoc address."""
    link = next((l for l in reversed(doc.get("ParentLinks") or []) if str(l.get("ParentTypeID")) == "1"), None)
    current = bool(version.get("IsCurrentVersion"))
    fragments = version.get("DocumentFragments") or []
    document_id = (fragments[0].get("EncryptedDocumentFragmentID") if current and fragments
                   else version.get("EncryptedDocumentVersionID"))
    kind = doc.get("DocumentTypeID") or {}
    if not document_id or link is None or not kind:
        return None
    return {"document_id": document_id, "node_id": link.get("NodeID"), "case_id": link.get("ParentID"),
            "doc_type_id": kind.get("CodeID"), "is_version_id": not current,
            "doc_type": kind.get("Description") or "", "doc_name": doc.get("DocumentName") or "",
            "event_name": (event.get("TypeId") or {}).get("Description") or ""}


def _own_identity(doc: dict) -> str:
    """An identity from the document's own ids only, for documents the shared one cannot tell apart."""
    stable = {"document": sorted(str(v) for k, v in _ids({"doc": doc}).items() if k.count(".") <= 1)}
    return "portal:" + hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


def documents_from_events(events: list[dict], case_number: str, portal_base: str) -> list[_PortalDocument]:
    """Every document of every event. An identity two documents share (siblings in one event can,
    because the event object holds them both) is replaced by one from each document's own ids:
    the batch skips a document whose identity it has already seen, which would clip the other."""
    documents = _documents_from_events(events, case_number, portal_base)
    counts: dict[str, int] = {}
    for document in documents:
        counts[document.identity] = counts.get(document.identity, 0) + 1
    shared = {identity for identity, n in counts.items() if n > 1}
    if not shared:
        return documents
    own = iter([doc for item in events for doc in (item.get("Event") or {}).get("Documents") or []])
    return [replace(document, identity=_own_identity(doc)) if document.identity in shared else document
            for document, doc in zip(documents, own)]


def _documents_from_events(events: list[dict], case_number: str, portal_base: str) -> list[_PortalDocument]:
    documents = []
    for item in events:
        event = item.get("Event") or {}
        for doc in event.get("Documents") or []:
            version = _current(doc)
            stable = _identity({"identity": _ids({"event": item, "doc": doc, "version": version})})
            kind = (event.get("TypeId") or {}).get("Description") or ""
            date = item.get("SortEventDate") or event.get("EventDate") or ""
            filed_by = "; ".join(f'{p.get("ConnectionType", "")} {(p.get("FormattedName") or "").strip()}'.strip()
                                 for p in event.get("Partys") or [] if p.get("ActKey") == "F")
            restricted = bool(doc.get("NotForPublicViewFlag") not in (0, "0", None, False)
                              or item.get("DocumentNotForPublicViewFlag"))
            documents.append(_PortalDocument(
                stable, doc.get("DocumentName") or "Document", "", "",
                "restricted_by_portal" if restricted else "",
                _event_title(date, kind, event.get("Comment") or ""), "#case-events", date,
                str(event.get("DocumentIndex") or ""), _created(event.get("TimestampCreate") or ""),
                filed_by, ((event.get("JudgeId") or {}).get("Description") or "").strip(),
                _viewer_url(portal_base, case_number, _viewer_parts(doc, version, event))))
    return documents
