"""Portal document adapter, based on the legacy scraper's observed ROA controls.

Evidence: ../pro-se-litigation-engine/app/scraper.py, _ENUM_DOC_ICONS_JS,
_capture_doc_via_click and _find_doc_links. No invented document endpoint or
print-to-PDF fallback. Current live markup has not been verified in this session.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from email.message import Message
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlparse

from contracts import CaptchaUnsolvedError, DocketError, IncompleteCollectionError, PaginationDiagnostics, PortalError, SearchAbortedError
from src.features._docket_files import _DocumentPayload, _PortalDocument, _event_title, _stop
from src.features._docket_pagination import _PaginationFailure, _ScopedPager


_DOC_SELECTOR = 'img[ng-click*="onLaunchDocumentViewerEvent"]'

# The ROA section/icon/anchor selectors below are copied from the legacy
# scraper. DOM attributes and Angular binding values are read at runtime;
# document identity fields/URLs are never fabricated from a case number.
# On the live portal (checked 2026-10-16) #case-events and #hearings are the
# section title bars (md-toolbar.roa-section-header); the rows live in the
# sibling md-card-content of the same md-card. A selector that is not a title
# bar is its own root.
_SECTION_ROOT = ("(el => el && el.matches('.roa-section-header') ? (el.closest('md-card') || el.parentElement) : el)"
                 "(document.querySelector(section))")

_DOCUMENTS_JS = r"""({section, stamp}) => {
    const root = SECTION_ROOT;
    if (!root) return {exists:false, documents:[], ready:false};
    const documents=[];
    const seen=new Set();
    const available=/a document is available\.?\s*click here to view the document\.?/i;
    const label=el=>[el.getAttribute('alt'),el.getAttribute('title'),el.getAttribute('aria-label'),
        ['A','BUTTON'].includes(el.tagName) ? el.textContent : ''].filter(Boolean).join(' ');
    const scopeOf=el=>{try{return window.angular ? angular.element(el).scope() : null;}catch(_){return null;}};
    const ids = (value, path='', out={}, seen=new Set()) => {
        if (!value || typeof value !== 'object' || seen.has(value)) return out;
        seen.add(value);
        for (const key of Object.keys(value).sort()) {
            // Encrypted*ID values may be per-session; plain DocumentID/VersionID are stable.
            if (key.startsWith('$') || /url|token|session|expire|signature|encrypted/i.test(key)) continue;
            const v=value[key], p=path ? path+'.'+key : key;
            if (/id$|key$/i.test(key) && /doc|attach|file|event/i.test(p) &&
                ['string','number'].includes(typeof v) && String(v)) out[p]=v;
            else if (v && typeof v === 'object' && path.split('.').length < 6) ids(v,p,out,seen);
        }
        return out;
    };
    // `picked` is one document of a control that opens several ({doc, version}):
    // each is its own record, read from the scope, never from the click.
    const add=(el, href, scope, expression, notPublic, picked) => {
        if(!picked && (seen.has(el) || Array.from(seen).some(other=>el.contains(other) || other.contains(el)))) return;
        seen.add(el);
        let box=el.closest('.roa-event-info-event') || el.closest('.roa-event-info');
        // When Angular debug scopes are disabled, the visible portal Index #
        // is an independent stable event key. Use only a uniquely indexed event.
        if(!box) for(let parent=el.parentElement;parent && root.contains(parent);parent=parent.parentElement) {
            const indexes=(parent.innerText || '').match(/Index\s*#\s*\d+/gi) || [];
            if(indexes.length===1) {box=parent;break;}
        }
        // A picked document's identity is its own ids: the event holds its siblings too.
        const values=picked ? {doc:picked.doc, version:picked.version} : {};
        if (!picked && scope && scope.event) values.event=scope.event;
        // Read the actual simple argument bindings; never invoke the click handler.
        const args=(expression.match(/onLaunchDocumentViewerEvent\((.*)\)/)||[])[1] || '';
        if (!picked && scope && scope.$eval) for (const arg of args.split(',')) {
            const key=arg.trim();
            if (/^[a-zA-Z_][\w]*(?:\.[\w]+)*$/.test(key)) {
                try { values[key]=scope.$eval(key); } catch (_) {}
            }
        }
        // The parts the portal's own click handler turns into the DisplayDoc
        // address (rt, ft, et in its controller): read, never invoked.
        let viewer=null;
        try {
            const doc=values.doc, version=values.version, ev=values.event || (scope && scope.event);
            const link=(doc.ParentLinks || []).filter(l=>String(l.ParentTypeID)==='1').pop();
            const current=!!version.IsCurrentVersion;
            const documentId=current ? version.DocumentFragments[0].EncryptedDocumentFragmentID : version.EncryptedDocumentVersionID;
            if (documentId && link && doc.DocumentTypeID) viewer={document_id:documentId,
                node_id:link.NodeID, case_id:link.ParentID, doc_type_id:doc.DocumentTypeID.CodeID,
                is_version_id:!current, doc_type:doc.DocumentTypeID.Description || '', doc_name:doc.DocumentName || '',
                event_name:(ev && ev.Event && ev.Event.TypeId && ev.Event.TypeId.Description) || ''};
        } catch (_) {}
        const identity=ids(values);
        for (const attr of Array.from(el.attributes))
            if (/doc.*(?:id|key)|attach.*(?:id|key)|file.*(?:id|key)/i.test(attr.name)) identity[attr.name]=attr.value;
        const filename=picked ? (picked.doc.DocumentName || 'Document') : el.getAttribute('download') || el.getAttribute('title') ||
            (el.tagName==='A' ? el.textContent.trim() : '') || 'Document';
        const token=stamp+'-'+documents.length;
        // Clicking a multi-document control opens a list, not a file: no click handle.
        if (!picked) el.setAttribute('data-prose-document-handle',token);
        const eventText=box ? box.innerText : '';
        const indexes=Array.from(eventText.matchAll(/Index\s*#\s*(\d+)/gi));
        // Row layout: date, availability text, event type, optional
        // description, then Filed By/Against/Party/Created/Index # lines.
        const heading=[];
        let eventDate='';
        for(const line of eventText.split('\n').map(s=>s.trim()).filter(Boolean)) {
            if(/^(?:Filed\s+By|Against|Party|Created)\s*:|^Index\s*#/i.test(line)) break;
            if(!eventDate && /^\d{1,2}\/\d{1,2}\/\d{4}$/.test(line)) {eventDate=line; continue;}
            if(/^(?:a\s+document\s+is|documents\s+are)\s+available|^click\s+here/i.test(line)) continue;
            heading.push(line);
        }
        // Catalog fields: Created time, Filed By parties, judicial officer.
        const lines=eventText.split('\n').map(s=>s.trim()).filter(Boolean);
        const created=(lines.map(l=>l.match(/^Created\s*:\s*(.+)$/i)).find(Boolean) || [])[1] || '';
        const filedBy=[];
        const filedAt=lines.findIndex(l=>/^Filed\s+By\s*:/i.test(l));
        if(filedAt>=0) for(const line of [lines[filedAt].replace(/^Filed\s+By\s*:\s*/i,''), ...lines.slice(filedAt+1)]) {
            if(/^(?:Against|Party|Created)\s*:|^Index\s*#/i.test(line)) break;
            if(line) filedBy.push(line.replace(/\s*;\s*$/,''));
        }
        const officer=((heading[0] || '').match(/\(Judicial Officer:\s*([^)]*)\)/i) || [])[1] || '';
        documents.push({token,href,viewer,identity,expression,filename,event_date:eventDate,
            event_created:created,event_filed_by:filedBy.join('; '),event_officer:officer.trim(),
            event_type:(heading[0] || '').replace(/\s*\(Judicial Officer:[^)]*\)\s*$/i,''),
            event_description:heading[1] || '',
            event_text:eventText,event_index:indexes.length===1 ? indexes[0][1] : '',section,
            unavailable:notPublic ? 'restricted_by_portal' : ''});
    };
    for (const img of root.querySelectorAll('img[ng-click*="onLaunchDocumentViewerEvent"]')) {
        const scope=scopeOf(img);
        const ev=scope && scope.event;
        add(img,'',scope,img.getAttribute('ng-click') || '',
            img.className.includes('not-allowed') || !!(ev && ev.DocumentNotForPublicViewFlag));
    }
    // A hearing's documents sit behind one icon that opens the portal's document
    // selector (live 2026-10-20 on 20CVD006144-590: event.Event.Documents, with
    // event.DocumentCount). Each is added from the scope, at its current version.
    let selectorAdvertised=0;
    for (const img of root.querySelectorAll('img[ng-click*="onLaunchDocumentSelectorEvent"]')) {
        const scope=scopeOf(img), ev=scope && scope.event;
        const count=Number(ev && ev.DocumentCount);
        selectorAdvertised+=Number.isInteger(count) && count>0 ? count : 1;
        for (const doc of (ev && ev.Event && ev.Event.Documents) || []) {
            const version=(doc.DocumentVersions || []).find(v=>v.IsCurrentVersion) || doc.DocumentVersion || {};
            add(img,'',scope,img.getAttribute('ng-click') || '',img.className.includes('not-allowed') ||
                !!ev.DocumentNotForPublicViewFlag || !['0',0,null,undefined,false].includes(doc.NotForPublicViewFlag),
                {doc, version});
        }
    }
    for (const box of root.querySelectorAll('.roa-event-info-event')) for (const a of box.querySelectorAll('a[href]')) {
        const text=(a.textContent || '').trim().toLowerCase(), href=a.href || '';
        if (text.includes('click here') || text.includes('view the document') || /documentid/i.test(href) || /\/document\//i.test(href))
            add(a,/^(?:javascript:|#)/i.test(a.getAttribute('href') || '') ? '' : href,
                scopeOf(a),a.getAttribute('ng-click') || '',a.getAttribute('aria-disabled')==='true');
    }
    // Match the actual accessibility wording supplied by the portal. A click
    // can live on an ancestor of the icon; read that ancestor's real binding.
    const candidates=Array.from(root.querySelectorAll('a,button,img[alt],img[title],[aria-label],[ng-click],[onclick]'));
    for(const el of candidates) {
        const text=label(el);
        const box=el.closest('.roa-event-info-event') || el.closest('.roa-event-info');
        if(!available.test(text) && !( /^click here$/i.test(text.trim()) && box && available.test(box.innerText || ''))) continue;
        const target=el.closest('a,button,[role="button"],[ng-click],[onclick]') || el;
        const scope=scopeOf(target) || scopeOf(el), ev=scope && scope.event;
        const href=target.tagName==='A' && target.getAttribute('href');
        add(target,href && !/^(?:javascript:|#)/i.test(href) ? target.href : '',scope,
            target.getAttribute('ng-click') || '',target.getAttribute('aria-disabled')==='true' ||
            target.classList.contains('not-allowed') || el.classList.contains('not-allowed') || !!(ev && ev.DocumentNotForPublicViewFlag));
    }
    for(const doc of documents) doc.event_document_count=documents.filter(d=>d.event_index && d.event_index===doc.event_index).length;
    const textCount=Array.from((root.innerText || '').matchAll(/a document is available\.?\s*click here to view the document\.?/gi)).length;
    const advertisedTargets=new Set(candidates.filter(el=>available.test(label(el)))
        .map(el=>el.closest('a,button,[role="button"],[ng-click],[onclick]') || el));
    const advertised=Math.max(textCount,advertisedTargets.size)+selectorAdvertised;
    const widgets=[];
    if (window.jQuery) for (const el of [root,...root.querySelectorAll('[id]')]) {
        const data=jQuery(el).data() || {};
        if ((data.kendoGrid || data.kendoListView) && el.id) widgets.push(el.id);
    }
    const expansion=Array.from(root.querySelectorAll('[aria-expanded="false"][aria-controls]'))
        .filter(el => ['A','BUTTON'].includes(el.tagName)).map(el=>el.getAttribute('aria-controls'));
    // Recognize standard pager semantics only. Unknown Angular paging is reported,
    // rather than guessing a control and declaring the document list complete.
    // An Angular Material pager (md-content.md-pagination with selectPage buttons)
    // is recognised, and walked by _MaterialPager, only when it is the section's
    // single pager and there is no Kendo widget to page as well.
    const materialNavs=Array.from(root.querySelectorAll('md-content.md-pagination'));
    const material=materialNavs.length===1 && widgets.length===0 &&
        materialNavs[0].querySelectorAll('button[ng-click^="selectPage("]').length>0;
    const unknown=Array.from(root.querySelectorAll('[ng-click]')).some(el =>
        !el.closest('.k-pager-wrap') && !el.matches('img[ng-click*="onLaunchDocumentViewerEvent"]') &&
        !(material && el.closest('md-content.md-pagination') && /^selectPage\(/.test(el.getAttribute('ng-click'))) &&
        /page|loadmore|load.more|showmore|show.more/i.test(el.getAttribute('ng-click')));
    const repeats=[];
    if (window.angular) for(const el of root.querySelectorAll('[ng-repeat]')) {
        const expr=el.getAttribute('ng-repeat') || '';
        const m=expr.match(/\bin\s+([\w.$]+)/);
        if(m) { try {
            const sc=angular.element(el).scope(), value=sc.$eval(m[1]);
            if(Array.isArray(value) && /limitTo|filter.*page|currentPage/i.test(expr)) repeats.push(value.length);
        } catch(_) {} }
    }
    // The portal's own event total for this section (roaSection.eventInfo.Count),
    // so a page that shows fewer events than the case has is never called complete.
    let eventTotal=null;
    try {
        const content=root.matches('md-card') && root.querySelector('md-card-content');
        const info=content && angular.element(content).scope().roaSection.eventInfo;
        if(info && Number.isInteger(info.Count)) eventTotal=info.Count;
    } catch(_) {}
    const eventRows=root.querySelectorAll('.roa-event-info-event').length;
    return {exists:true,documents,advertised,widgets,expansion,material_pager:material,event_total:eventTotal,event_rows:eventRows,unknown_pagination:unknown || repeats.length>0,
        ready:!!root.querySelector('.roa-event-info, .roa-event-info-event, .roa-pad-0'),
        busy:root.getAttribute('aria-busy')==='true'};
}""".replace("SECTION_ROOT", _SECTION_ROOT)

_EXPAND_SECTION_JS = """({section, id}) => {
    const root=SECTION_ROOT;
    const control=root && Array.from(root.querySelectorAll('[aria-controls]'))
        .find(el=>el.getAttribute('aria-controls')===id && el.getAttribute('aria-expanded')==='false');
    if(control) control.click();
}""".replace("SECTION_ROOT", _SECTION_ROOT)


# Angular Material pager used by the live Case Events list (checked 2026-10-17 on
# 26CV026858-910): md-content.md-pagination, numbered buttons selectPage(page.number)
# with the active one marked md-primary, and a Next button that is disabled on the
# last page. The portal shows no event total, so a page is verified by its number
# and by its event count against the first page's.
_MATERIAL_DOM = r"""
const root = SECTION_ROOT;
const navs = root ? Array.from(root.querySelectorAll('md-content.md-pagination')) : [];
const rows = root ? Array.from(root.querySelectorAll('.roa-event-info-event')) : [];
const buttons = navs.length === 1 ? Array.from(navs[0].querySelectorAll('button[ng-click]')) : [];
const numbered = buttons.filter(b => b.getAttribute('ng-click') === 'selectPage(page.number)');
const active = numbered.filter(b => b.classList.contains('md-primary'));
const next = buttons.find(b => b.getAttribute('ng-click') === 'selectPage(page + 1)');
// The events' own Index # numbers: a page cannot hold the previous page's events.
const eventIds = rows.map(r => ((r.innerText || '').match(/Index\s*#\s*(\d+)/i) || [])[1] || '').join(',');
let hash = 5381;
for (const ch of rows.map(r => r.innerText).join('|')) hash = ((hash * 33) ^ ch.charCodeAt(0)) >>> 0;
// The portal's own record of the page it is showing: the rows on screen must be
// the events of that page, or the pager is mid-render (index moves first).
let dataPage = null, dataEvents = null, dataTotal = null;
try {
    const content = root && root.matches('md-card') && root.querySelector('md-card-content');
    const info = content && angular.element(content).scope().roaSection.eventInfo;
    if (info && Array.isArray(info.Events)) { dataPage = info.CurrentPage; dataEvents = info.Events.length; }
    if (info && Number.isInteger(info.Count)) dataTotal = info.Count;
} catch (_) {}
const state = {navs: navs.length, rows: rows.length, data_page: dataPage, data_events: dataEvents, data_total: dataTotal,
    numbers: numbered.map(b => Number(b.textContent.trim())),
    index: active.length === 1 ? Number(active[0].textContent.trim()) : null,
    next: !!next && !next.disabled && next.getAttribute('aria-disabled') !== 'true',
    busy: !!root && (root.getAttribute('aria-busy') === 'true' || !!root.querySelector('[aria-busy="true"]')),
    signature: rows.length + ':' + hash, event_ids: eventIds.replace(/,/g, '') ? eventIds : ''};
""".replace("SECTION_ROOT", _SECTION_ROOT)

_MATERIAL_STATE_JS = "({section}) => {" + _MATERIAL_DOM + "return state;}"
_MATERIAL_NEXT_JS = "({section}) => {" + _MATERIAL_DOM + "if (!next || !state.next) return false; next.click(); return true;}"
_MATERIAL_READY_JS = ("({section, target, previous, expected, previousIds}) => {" + _MATERIAL_DOM +
                      "return !state.busy && state.index === target && state.rows > 0 && state.signature !== previous &&"
                      " (expected == null || state.rows === expected) &&"
                      " (!state.event_ids || state.event_ids !== previousIds);}")


class _MaterialPager(_ScopedPager):
    """Page-by-page navigation of one section's Angular Material pager."""

    def __init__(self, page, section, checkpoint, pace, timeout_error, timeout_ms=45_000):
        # The portal's page responses are sometimes slow (Lee 26CV000427-800 page 2 took longer than 15 s).
        super().__init__(page, {"id": section.lstrip("#"), "kind": "documents"}, checkpoint, pace,
                         timeout_error, timeout_ms)
        self.section = section

    def state(self) -> dict:
        return self.page.evaluate(_MATERIAL_STATE_JS, {"section": self.section})

    def advance(self, index: int, previous: str, expected: int | None = None, previous_ids: str = "") -> None:
        """Open page `index`. `expected` is the rows that page must show (portal total and
        page size); a half-rendered page still showing the previous page's rows never matches."""
        self.checkpoint()
        self.pace()
        arg = {"section": self.section, "target": index, "previous": previous, "expected": expected,
               "previousIds": previous_ids}
        try:
            if not self.page.evaluate(_MATERIAL_NEXT_JS, arg):
                raise _PaginationFailure(self.owner["id"], index, "missing_next")
            try:
                self.wait(_MATERIAL_READY_JS, arg)
            except self.timeout_error as exc:
                # One last look: the page may have finished loading as the wait gave up.
                if not self.page.evaluate(_MATERIAL_READY_JS, arg):
                    raise _PaginationFailure(self.owner["id"], index, "navigation_timeout", self._timeout_evidence(expected)) from exc
        except (DocketError, _PaginationFailure):
            raise
        except Exception as exc:
            raise _PaginationFailure(self.owner["id"], index, "navigation_error") from exc

    def _timeout_evidence(self, expected):
        """What the page looked like when the wait gave up: rows on screen against the rows
        the page must show, the portal's event count, and the page the pager had reached."""
        try:
            state = self.state()
            return PaginationDiagnostics("events", expected or 0, state["rows"], state.get("data_total") or 0, 0, 0,
                                         state.get("data_events"), state.get("index"))
        except Exception:
            return None


_URI_SAFE = "!'()*"  # what JavaScript's encodeURIComponent leaves alone


def _viewer_url(base: str, case_number: str, parts: dict | None) -> str:
    """The DisplayDoc address the portal's click handler would open, from page data.

    Mirrors the portal's own et(): documentID, caseNum, locationId, caseId,
    docTypeId, isVersionId, then docType, docName and eventName when present.
    """
    if not parts or not parts.get("document_id") or not case_number:
        return ""
    query = [("documentID", parts["document_id"]), ("caseNum", case_number),
             ("locationId", parts.get("node_id", "")), ("caseId", parts.get("case_id", "")),
             ("docTypeId", parts.get("doc_type_id", "")),
             ("isVersionId", "true" if parts.get("is_version_id") else "false")]
    for key, field in (("docType", "doc_type"), ("docName", "doc_name"), ("eventName", "event_name")):
        if parts.get(field):
            query.append((key, parts[field]))
    return base.rstrip("/") + "/DocumentViewer/DisplayDoc?" + "&".join(
        f"{key}={quote(str(value), safe=_URI_SAFE)}" for key, value in query)


def _identity(item: dict) -> str:
    def canonical(fields):
        groups = {}
        for key, value in fields.items():
            kind = next((k for k in ("attachment", "document", "file", "event")
                         if ("attach" if k == "attachment" else "doc" if k == "document" else k) in key.lower()), "other")
            groups.setdefault(kind, set()).add(str(value))
        # A stable document id must not change when its event is edited or
        # another attachment is added. Explicit attachment ids remain distinct.
        wanted = ("document", "attachment") if "attachment" in groups else (
            ("document",) if "document" in groups else ("file",) if "file" in groups else tuple(groups))
        stable = {k: sorted(groups[k]) for k in wanted if k in groups}
        return "portal:" + hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()

    if item.get("identity"):
        return canonical(item["identity"])
    href = item.get("href", "")
    if href:
        url = urlparse(href)
        pairs = [(k.lower(), v) for k, v in parse_qsl(url.query) if
                 any(s in k.lower() for s in ("documentid", "documentkey", "attachmentid", "fileid"))]
        if pairs:
            return canonical(dict(pairs))
        if "/document/" in url.path.lower():
            tail = unquote(url.path.rstrip("/").split("/")[-1])
            if re.fullmatch(r"\d+|[0-9a-fA-F-]{32,36}", tail):
                return canonical({"documentid": tail})
    if item.get("event_index") and item.get("event_document_count") == 1:
        # The visible Index # identifies an event within this case/section.
        # Never use it to collapse multiple unidentified attachments into one.
        value = ["hearing" if item.get("section") == "#hearings" else "event", item["event_index"]]
        return "event-index:" + hashlib.sha256(json.dumps(value).encode()).hexdigest()
    return ""


def _response_filename(headers: dict) -> str:
    message = Message()
    message['content-disposition'] = headers.get('content-disposition', '')
    return message.get_filename() or ""


class _DocumentBrowser:
    TAB_TIMEOUT_MS = 60_000  # how long a viewer address may take to clear the bot check and download

    def __init__(self, portal):
        self.portal = portal
        self._case_number = ""

    @property
    def _direct_misses(self):
        # On the portal, not here: download_document builds a new browser per call.
        return getattr(self.portal, "_direct_misses", 0)

    @_direct_misses.setter
    def _direct_misses(self, value):
        self.portal._direct_misses = value

    def _portal_base(self) -> str:
        parsed = urlparse(getattr(self.portal._page, "url", "") or "")
        return f"{parsed.scheme}://{parsed.netloc}/Portal" if parsed.scheme in ("http", "https") and parsed.netloc else ""

    @staticmethod
    def _documents(snapshot, section, index, uncertain, base="", case_number=""):
        items = snapshot.get("documents", [])
        advertised = snapshot.get("advertised", 0)
        if advertised > len(items):
            diagnostic = PaginationDiagnostics("document_controls", advertised, len(items), advertised, advertised, 1)
            uncertain.append((section, index, "advertised_document_control_missing", diagnostic))
        identified = sum(bool(_identity(item)) for item in items)
        for item in items:
            identity = _identity(item)
            if not identity:
                expected = max(advertised, len(items))
                diagnostic = PaginationDiagnostics("document_identity", expected, identified, expected, expected, 1)
                uncertain.append((section, index, "missing_stable_document_identity", diagnostic))
                continue
            title = _event_title(item.get("event_date", ""), item.get("event_type", ""), item.get("event_description", ""))
            yield _PortalDocument(identity, item["filename"], item["token"], item.get("href", ""),
                                  item.get("unavailable", ""), title, section,
                                  item.get("event_date", ""), item.get("event_index", ""), item.get("event_created", ""),
                                  item.get("event_filed_by", ""), item.get("event_officer", ""),
                                  _viewer_url(base, case_number, item.get("viewer")) if base else "")

    @staticmethod
    def _check_event_total(section, index, snapshot, observed, uncertain):
        """The events read across all pages must equal the portal's own event total."""
        total = snapshot.get("event_total")
        if total is not None and observed != total:
            uncertain.append((section, index, "document_event_total_mismatch"))

    def _material_page(self, section, index, first, uncertain, stop):
        """Verify the current page of the section's Material pager, then open the next.

        `first` is the first page's state. Returns the state to pass on for the
        next page, or None when the last page was verified or a problem was
        recorded in `uncertain`.
        """
        portal = self.portal
        pager = _MaterialPager(portal._page, section, lambda: (_stop(stop), portal._handle_captcha()),
                               lambda: portal._pause(stop), portal._timeout_error)
        state = pager.state()
        size = (first or state)["rows"]
        if state["navs"] != 1:
            reason = "document_pager_ambiguous"
        elif state["busy"] or state["index"] != index:
            reason = "document_pager_page_mismatch"
        elif state["rows"] < 1 or state["rows"] > size or state["next"] and state["rows"] != size:
            reason = "document_row_count_mismatch"
        elif not state["next"] and index != max(state["numbers"], default=0):
            reason = "document_pager_end_mismatch"
        else:
            reason = ""
        if reason:
            uncertain.append((section, index, reason))
            return None
        if not state["next"]:
            return None
        try:
            total = state.get("data_total")
            expected = min(size, max(0, total - index * size)) if total is not None else None
            pager.advance(index + 1, state["signature"], expected or None, state.get("event_ids", ""))
        except Exception as exc:
            if isinstance(exc, (SearchAbortedError, CaptchaUnsolvedError)):
                raise
            issue = getattr(exc, "issue", None)
            uncertain.append((section, index + 1, issue.reason if issue else "document_navigation_failed",
                              *([issue.diagnostics] if issue and issue.diagnostics else [])))
            return None
        return first or state

    def _expand_lazy(self, section, stamp, uncertain, stop):
        page = self.portal._page
        waiter = _ScopedPager(page, {"id": section.lstrip("#"), "kind": "documents"},
                              lambda: (_stop(stop), self.portal._handle_captcha()),
                              lambda: self.portal._pause(stop), self.portal._timeout_error)
        expanded = set()
        while True:
            snapshot = page.evaluate(_DOCUMENTS_JS, {"section": section, "stamp": stamp})
            controls = [c for c in snapshot.get("expansion", []) if c not in expanded]
            if not controls:
                return snapshot
            for control in controls:
                expanded.add(control)
                _stop(stop)
                page.evaluate(_EXPAND_SECTION_JS, {"section": section, "id": control})
                try:
                    waiter.wait("""({section,id})=>{
                        const root=SECTION_ROOT, target=document.getElementById(id);
                        const closed=root && Array.from(root.querySelectorAll('[aria-controls]')).some(el=>
                            el.getAttribute('aria-controls')===id && el.getAttribute('aria-expanded')==='false');
                        return !closed && target && target.getAttribute('aria-busy')!=='true' &&
                            (target.matches('.roa-event-info, .roa-event-info-event, .roa-pad-0') ||
                             target.querySelector('.roa-event-info, .roa-event-info-event, .roa-pad-0'));
                    }""".replace("SECTION_ROOT", _SECTION_ROOT), {"section":section, "id":control})
                except self.portal._timeout_error:
                    uncertain.append((section, 1, "document_expansion_timeout"))

    def iter_case(self, case_number, on_progress=None, stop=None):
        _stop(stop)
        self._case_number = case_number
        self._direct_misses = 0  # a new case gets a fresh chance at the direct fetch
        self.portal._open_case(case_number)
        page = self.portal._page
        uncertain = []
        if not getattr(self.portal, "_case_settled", True):
            # Still loading after the settle cap: collect what is there, but
            # never call it complete. Saved files stay; the next run retries.
            uncertain.append(("case", 1, "case_page_not_settled"))
        missing_sections = False
        for section in ("#case-events", "#hearings"):
            _stop(stop)
            stamp = hashlib.sha256(f"{case_number}:{section}:{time.monotonic()}".encode()).hexdigest()[:20]
            snapshot = page.evaluate(_DOCUMENTS_JS, {"section": section, "stamp": stamp})
            if not snapshot.get("exists"):
                if (section == "#hearings" and not missing_sections
                        and getattr(self.portal, "_case_settled", True)):
                    # A case with no hearings has no Hearings section. Once the
                    # page has settled and Case Events was found, that is the
                    # whole page, not a section that failed to load.
                    continue
                uncertain.append((section, 1, "document_section_missing"))
                missing_sections = True
                continue
            waiter = _ScopedPager(page, {"id": section.lstrip("#"), "kind": "documents"},
                                  lambda: (_stop(stop), self.portal._handle_captcha()),
                                  lambda: self.portal._pause(stop), self.portal._timeout_error)
            self._expand_lazy(section, stamp, uncertain, stop)
            # Existing legacy readiness selectors, with an explicit incomplete result
            # when a lazy section never becomes ready.
            try:
                waiter.wait("""section=>{
                    const root=SECTION_ROOT;
                    return root && root.getAttribute('aria-busy')!=='true' &&
                        root.querySelector('.roa-event-info, .roa-event-info-event, .roa-pad-0');
                }""".replace("SECTION_ROOT", _SECTION_ROOT), section)
            except self.portal._timeout_error:
                uncertain.append((section, 1, "document_section_timeout"))
            snapshot = page.evaluate(_DOCUMENTS_JS, {"section": section, "stamp": stamp})
            widgets = snapshot.get("widgets", [])
            owners = widgets or [None]
            if (not widgets and not snapshot.get("material_pager")
                    and (snapshot.get("event_total") or 0) > snapshot.get("event_rows", 0)):
                # The portal reports more events than are drawn and the pager
                # (ng-if totalPages > 1) is not there yet. Give it time to render;
                # if it never does, the event total check reports the case.
                try:
                    waiter.wait("""section=>{
                        const root=SECTION_ROOT;
                        return !!root && !!root.querySelector('md-content.md-pagination');
                    }""".replace("SECTION_ROOT", _SECTION_ROOT), section)
                except self.portal._timeout_error:
                    pass
            for owner in owners:
                index = 1
                material = None
                observed = 0
                # With a pager, read every page before downloading anything: downloading
                # page 1 takes minutes, and the case page does not reliably survive them.
                pending = []
                while True:
                    _stop(stop)
                    self.portal._handle_captcha()
                    snapshot = self._expand_lazy(section, f"{stamp}-{index}", uncertain, stop)
                    if snapshot.get("unknown_pagination") or snapshot.get("busy"):
                        uncertain.append((section, index, "unverified_document_pagination"))
                    found = self._documents(snapshot, section, index, uncertain, self._portal_base(), self._case_number)
                    if snapshot.get("material_pager"):
                        pending.extend(found)
                    else:
                        yield from found
                    observed += snapshot.get("event_rows", 0)
                    if not owner:
                        if not snapshot.get("material_pager"):
                            self._check_event_total(section, index, snapshot, observed, uncertain)
                            break
                        before = len(uncertain)
                        outcome = self._material_page(section, index, material, uncertain, stop)
                        if not outcome:
                            if len(uncertain) == before:
                                self._check_event_total(section, index, snapshot, observed, uncertain)
                            break
                        material, index = outcome, index + 1
                        continue
                    pager = _ScopedPager(page, {"id": owner, "kind": "documents"},
                                         lambda: (_stop(stop), self.portal._handle_captcha()),
                                         lambda: self.portal._pause(stop), self.portal._timeout_error)
                    state = pager.state()
                    total, size = state.get("total"), state.get("size")
                    if total is None or not size or state.get("index") != index:
                        uncertain.append((owner, index, "document_pager_metadata"))
                        break
                    # Event grids do not contain a.caseLink; use their dataSource
                    # view count as a raw event count, independent of document IDs.
                    actual = page.evaluate("""id=>{
                        const root=document.getElementById(id), data=window.jQuery && root && jQuery(root).data();
                        const w=data && (data.kendoGrid || data.kendoListView);
                        return w && w.dataSource ? w.dataSource.view().length : null;
                    }""", owner)
                    if actual != min(size, max(0, total - (index-1)*size)):
                        expected = min(size, max(0, total - (index-1)*size))
                        diagnostics = PaginationDiagnostics("events", expected, actual or 0, total, size, 1,
                                                            state.get("widget_total"), state.get("pager_total"))
                        uncertain.append((owner, index, "document_row_count_mismatch", diagnostics))
                        break
                    if index * size >= total:
                        break
                    try:
                        pager.advance(index + 1)
                    except Exception as exc:
                        if isinstance(exc, (SearchAbortedError, CaptchaUnsolvedError)):
                            raise
                        issue = getattr(exc, "issue", None)
                        uncertain.append((owner, index + 1, issue.reason if issue else "document_navigation_failed"))
                        break
                    index += 1
                yield from pending
        if missing_sections:
            # Salvage identifiable controls from the actual page when legacy
            # section IDs differ. Do not navigate a body-wide pager or claim
            # complete collection without verifying those missing sections.
            snapshot = page.evaluate(_DOCUMENTS_JS, {"section":"body", "stamp":f"fallback-{time.monotonic_ns()}"})
            yield from self._documents(snapshot, "body", 1, uncertain, self._portal_base(), self._case_number)
        if uncertain:
            scope, index, reason, *extra = uncertain[0]
            raise IncompleteCollectionError(scope, index, reason, diagnostics=extra[0] if extra else None)

    def download(self, document: _PortalDocument, stop=None) -> _DocumentPayload:
        _stop(stop)
        self.portal._pause_document(stop)
        if document.url:
            return self._fetch(document.url, document.filename, stop)
        if document.viewer_url and self._direct_misses < 3:
            for attempt in range(3 if self._direct_misses == 0 else 1):
                try:
                    payload = self._fetch_direct(document.viewer_url, document.filename)
                    self._direct_misses = 0
                    return payload
                except (SearchAbortedError, CaptchaUnsolvedError):
                    raise
                except Exception:
                    # The portal's bot check answers a plain request with 202 until it
                    # clears: give it a few seconds before asking again.
                    if attempt < 2:
                        self._wait(min(3.0, self.portal._delay_range[1]), stop)
            self._direct_misses += 1
        if document.viewer_url:
            # A plain request is blocked until the browser has cleared the portal's bot check.
            # The same address in a tab clears it by itself and then downloads the file; it needs
            # no click handle, so it works after the pager has moved on. A cleared session also
            # lets the next plain request through, so direct fetches get another chance.
            try:
                payload = self._fetch_in_tab(document.viewer_url, document.filename, stop)
                self._direct_misses = 0
                return payload
            except (SearchAbortedError, CaptchaUnsolvedError):
                raise
            except Exception:
                pass  # the click below is the last resort
        page = self.portal._page
        handle = page.query_selector(f'[data-prose-document-handle="{document.token}"]')
        if handle is None:
            raise PortalError("document_handle_expired_rediscover_required")
        downloads, popups, responses = [], [], []
        callbacks = []

        def watch(target):
            for event, callback in (("download", lambda value: downloads.append(value)),
                                    ("response", lambda value: responses.append(value))):
                target.on(event, callback)
                callbacks.append((target, event, callback))

        def popup_opened(popup):
            # A human may open an unrelated tab while this job is active.
            # Only watch/close descendants of the document click's source page.
            if popup.opener() not in [page, *popups]:
                return
            popups.append(popup)
            watch(popup)

        watch(page)
        self.portal._ctx.on("page", popup_opened)  # register before click; fast redirects cannot outrun it
        original_url = page.url
        try:
            handle.click(timeout=15_000)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                _stop(stop)
                if downloads:
                    download = downloads[0]
                    path = download.path()
                    if download.failure() or not path:
                        raise PortalError("document_browser_download_failed")
                    data = Path(path).read_bytes()
                    return _DocumentPayload(data, download.suggested_filename or document.filename)
                for response in list(responses):
                    content_type = response.headers.get("content-type", "").lower()
                    binary_navigation = response.request.is_navigation_request() and (
                        content_type.startswith("image/") or content_type.startswith("application/")
                        and not any(t in content_type for t in ("html", "json", "javascript", "xml")))
                    if binary_navigation or "attachment" in response.headers.get("content-disposition", "").lower():
                        try:
                            return self._payload(response, document.filename)
                        except Exception as exc:
                            message = str(exc)
                            evicted = "Network.getResponseBody" in message and any(
                                text in message for text in (
                                    "No resource with given identifier found", "No data found for resource",
                                )
                            )
                            closed_popup = "Target page, context or browser has been closed" in message and not page.is_closed()
                            if not (evicted or closed_popup) or page.is_closed():
                                raise
                            # Chrome's PDF viewer can consume/evict the captured
                            # response before CDP reads it. Fetch its observed URL
                            # once through this same authenticated context. The
                            # existing HTTP/content checks still reject failures.
                            return self._fetch(response.url, document.filename, stop)
                for target in popups:
                    if not target.is_closed() and target.url not in ("", "about:blank"):
                        self._captcha(target)
                        refs = self._viewer_sources(target)
                        for ref in refs:
                            return self._viewer_document(target, ref, document.filename, stop)
                if page.url != original_url:
                    self._captcha(page)
                    refs = self._viewer_sources(page)
                    if refs:
                        return self._viewer_document(page, refs[0], document.filename, stop)
                page.wait_for_timeout(100)  # pumps Playwright events; cancellation checked each loop
            raise PortalError("document_download_timeout")
        finally:
            self.portal._ctx.remove_listener("page", popup_opened)
            for target, event, callback in callbacks:
                target.remove_listener(event, callback)
            for download in downloads:
                try:
                    download.cancel()  # no-op after completion; release an interrupted capture
                    download.delete()  # only captures started by this click
                except Exception:
                    pass
            for popup in popups:
                try:
                    if not popup.is_closed():
                        popup.close()
                except Exception:
                    pass
            if not page.is_closed() and page.url != original_url:
                try:
                    page.goto(original_url, wait_until="domcontentloaded", timeout=30_000)
                except Exception:
                    pass  # next discovery reopens the case; preserve download/abort

    def _captcha(self, page):
        original = self.portal._page
        try:
            self.portal._page = page
            self.portal._handle_captcha()
        finally:
            self.portal._page = original

    @staticmethod
    def _viewer_sources(page):
        # Standard HTML embedded-document elements; no portal endpoint guesses.
        return page.evaluate("""() => Array.from(document.querySelectorAll('embed[src], object[data], iframe[src]'))
            .map(el=>el.src || el.data).filter(url=>url && /^(https?:|blob:)/i.test(url))""") or []

    def _viewer_document(self, page, url, filename, stop, depth=0):
        if not url.startswith("blob:"):
            return self._fetch(url, filename, stop, depth)
        _stop(stop)
        result = page.evaluate("""async url=>{
            const response=await fetch(url), blob=await response.blob();
            return {data:Array.from(new Uint8Array(await blob.arrayBuffer())), type:blob.type};
        }""", url)
        _stop(stop)
        return _DocumentPayload(bytes(result["data"]), filename, result["type"] or "application/octet-stream")

    @staticmethod
    def _payload(response, filename):
        headers = response.headers
        status = response.status
        # HTTP failures alone cannot establish a public-access restriction:
        # an expired signed URL or session can produce the same response.
        # Only the portal's observed restriction flag is counted unavailable.
        if not 200 <= status < 300:
            raise PortalError(f"document_http_{status}")
        if status == 206:
            raise PortalError("document_partial_response")
        data = response.body()
        length = headers.get("content-length", "")
        expected = int(length) if length.isdigit() and not headers.get("content-encoding") else None
        return _DocumentPayload(data, _response_filename(headers) or filename,
                                headers.get("content-type", "application/octet-stream"), expected)

    @staticmethod
    def _wait(seconds, stop):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            _stop(stop)
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))

    def _fetch_in_tab(self, url, filename, stop):
        """Open the viewer address in a job-owned tab and take the file the browser downloads."""
        _stop(stop)
        tab = self.portal._ctx.new_page()
        try:
            with tab.expect_download(timeout=self.TAB_TIMEOUT_MS) as started:
                try:
                    tab.goto(url, wait_until="commit", timeout=self.TAB_TIMEOUT_MS)
                except Exception:
                    pass  # navigating to a download raises "Download is starting"; the event is what counts
            download = started.value
            if download.failure():
                raise PortalError("document_browser_download_failed")
            path = download.path()
            if not path:
                raise PortalError("document_browser_download_failed")
            return _DocumentPayload(Path(path).read_bytes(), download.suggested_filename or filename,
                                    "application/pdf")
        finally:
            tab.close()

    def _fetch_direct(self, url, filename):
        """Plain GET of the portal's own viewer address with the browser session.

        Only a 200 that is not HTML counts. The portal's bot check answers 202
        with an HTML page until the session has cleared it; that, any other
        status, or HTML raises so the caller uses the click.
        """
        response = self.portal._ctx.request.get(url, timeout=45_000, fail_on_status_code=False)
        try:
            if response.status != 200:
                raise PortalError(f"direct_http_{response.status}")
            payload = self._payload(response, filename)
            if "html" in payload.content_type.lower():
                raise PortalError("direct_returned_html")
            return payload
        finally:
            response.dispose()

    def _fetch(self, url, filename, stop, depth=0):
        _stop(stop)
        if depth > 3:
            raise PortalError("document_viewer_redirect_limit")
        response = self.portal._ctx.request.get(url, timeout=45_000, fail_on_status_code=False)
        try:
            payload = self._payload(response, filename)
            _stop(stop)
            if "html" not in payload.content_type.lower():
                return payload
            # Inspect an actual returned viewer in a job-owned tab. Never print it.
            tab = self.portal._ctx.new_page()
            try:
                tab.goto(url, wait_until="domcontentloaded", timeout=30_000)
                self._captcha(tab)
                refs = self._viewer_sources(tab)
                if not refs:
                    raise PortalError("document_html_login_or_unrecognized_viewer")
                return self._viewer_document(tab, refs[0], filename, stop, depth + 1)
            finally:
                tab.close()
        finally:
            response.dispose()
