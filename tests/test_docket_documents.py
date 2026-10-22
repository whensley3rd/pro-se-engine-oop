"""Synthetic ROA markup/local HTTP only. These tests do not verify live portal markup."""
import json
import re
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.sync_api import TimeoutError as PWTimeout

from contracts import IncompleteCollectionError, PortalError, SearchAbortedError
from src.features.docket import _PlaywrightPortal
from src.features._docket_documents import _DocumentBrowser, _identity
from src.features._docket_files import _CaseFileStore, _DocumentPayload, _PortalDocument, _validate_document
from src.testing.mocks import _simple_pdf
from tests.test_docket_pagination import browser
from tests.test_docket_pagination import load, party


@pytest.fixture
def server():
    data = _simple_pdf(["original filing"])
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(self.path)
            if "portal=authenticated" not in (self.headers.get("Cookie") or ""):
                self.send_response(401); self.end_headers(); return
            if self.path.startswith("/Portal/DocumentViewer/DisplayDoc"):
                if "documentID=TABONLY" in self.path and "waf=1" not in (self.headers.get("Cookie") or ""):
                    # the bot check: HTML with a script that sets the cookie and reloads
                    self.send_response(202); self.send_header("Content-Type", "text/html"); self.end_headers()
                    self.wfile.write(b"<html><script>document.cookie='waf=1; path=/';location.reload()</script></html>"); return
                if "documentID=CHALLENGE" in self.path:
                    self.send_response(202); self.send_header("Content-Type", "text/html"); self.end_headers(); return
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", 'attachment; filename="Direct.pdf"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers(); self.wfile.write(data); return
            if self.path.startswith("/redirect"):
                self.send_response(302); self.send_header("Location", "/document/original"); self.end_headers(); return
            if "token=expired" in self.path:
                self.send_response(403); self.end_headers(); return
            if self.path.startswith("/document/"):
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", 'attachment; filename="Original.pdf"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers(); self.wfile.write(data[:40] if "interrupted" in self.path else data); return
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            if self.path.startswith("/viewer"):
                self.wfile.write(b'<html><embed src="/document/original"></html>')
            elif self.path.startswith("/login"):
                self.wfile.write(b'<html><form>Sign in</form></html>')
            else:
                self.wfile.write(b'<html><div id="case-events"><div class="roa-event-info"><img title="Complaint" ng-click="onLaunchDocumentViewerEvent(event)" onclick="window.open(\'/redirect\')"></div></div><div id="hearings"><div class="roa-pad-0"></div></div><script>window.angular={element:el=>({scope:()=>({event:{EventId:"e1",DocumentId:"d1"}})})};</script></html>')
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True); thread.start()
    yield f"http://127.0.0.1:{server.server_port}", data, calls
    server.shutdown(); server.server_close(); thread.join()


@pytest.fixture(autouse=True)
def _short_tab_timeout(monkeypatch):
    monkeypatch.setattr(_DocumentBrowser, "TAB_TIMEOUT_MS", 3000)


@pytest.fixture
def portal(browser):
    context = browser.new_context(accept_downloads=True)
    page = context.new_page()
    portal = _PlaywrightPortal("unused", delay_range=(0,0))
    portal._page, portal._ctx, portal._timeout_error = page, context, PWTimeout
    portal._open_case = lambda number: None
    yield portal
    context.close()


@pytest.mark.parametrize("path", ["/document/original", "/redirect", "/viewer"])
def test_authenticated_direct_redirect_and_embedded_viewer_originals(portal, server, path):
    base, data, calls = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    payload = _DocumentBrowser(portal).download(_PortalDocument("d1", "Complaint", "", base+path))
    _validate_document(payload)
    assert payload.data == data and payload.filename == "Original.pdf"
    assert portal._ctx.pages == [portal._page]


def test_popup_redirect_download_watcher_registered_before_click_and_keeps_user_tab(portal, server):
    base, data, calls = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    portal._page.goto(base)
    user_tab = portal._ctx.new_page()
    adapter = _DocumentBrowser(portal)
    iterator = adapter.iter_case("C1")
    document = next(iterator)
    payload = adapter.download(document)
    assert payload.data == data and payload.filename == "Original.pdf"
    assert list(iterator) == []
    assert not user_tab.is_closed() and set(portal._ctx.pages) == {portal._page, user_tab}


def test_docket_print_captures_only_its_own_popup(portal, monkeypatch):
    page = portal._page
    page.set_content('<button onclick="window.open(\'about:blank#case-print\')">Print</button>')
    unrelated = []

    class Control:
        def click(self):
            unrelated.append(portal._ctx.new_page())
            page.locator("button").click()

    monkeypatch.setattr(portal, "_print_control", lambda target: Control())
    monkeypatch.setattr(portal, "_pdf_via_cdp", lambda target: target.url.encode())
    assert portal._do_print_docket("C1") == b"about:blank#case-print"
    assert not unrelated[0].is_closed()
    assert set(portal._ctx.pages) == {page, unrelated[0]}


@pytest.mark.parametrize("path,body_error,source_closed,saved", [
    ("/document/original", "Protocol error (Network.getResponseBody): No resource with given identifier found", False, 1),
    ("/document/original", "Protocol error (Network.getResponseBody): No data found for resource", False, 1),
    ("/document/original", "Target page, context or browser has been closed", False, 1),
    ("/document/original", "Target page, context or browser has been closed", True, 0),
    ("/document/original?token=expired", "Protocol error (Network.getResponseBody): No resource with given identifier found", False, 0),
    ("/login", "Protocol error (Network.getResponseBody): No resource with given identifier found", False, 0),
    ("/document/original", "unrelated transport failure", False, 0),
])
def test_evicted_pdf_response_refetches_observed_url_with_authentication_and_validates(
    portal, server, tmp_path, path, body_error, source_closed, saved,
):
    """Synthetic capture of the exact CDP error recorded in the user's ledger."""
    from types import SimpleNamespace
    from src.features._docket_files import _FilingBatch

    base, original, calls = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    real_page = portal._page
    user_tab = portal._ctx.new_page()
    callbacks = {}

    def missing_body():
        raise RuntimeError(body_error)

    response = SimpleNamespace(
        headers={"content-type":"application/pdf"}, status=200, url=base+path,
        request=SimpleNamespace(is_navigation_request=lambda: True), body=missing_body,
    )
    handle = SimpleNamespace(click=lambda **kwargs: callbacks["response"](response))
    portal._page = SimpleNamespace(
        url=base, query_selector=lambda selector: handle, is_closed=lambda: source_closed,
        on=lambda name, callback: callbacks.__setitem__(name, callback),
        remove_listener=lambda name, callback: callbacks.pop(name),
    )
    doc = _PortalDocument("d1", "Original.pdf", "observed-control")
    portal.iter_documents = lambda *args: iter([doc])
    batch = _FilingBatch()
    batch.process(portal, "C1", tmp_path / "CaseFiles")
    result = batch.report()
    assert result.saved == saved
    assert result.failed == (0 if source_closed else 1-saved)
    assert result.complete is bool(saved)
    manifest = json.loads((tmp_path / "CaseFiles/.prose-case-files.json").read_text())
    if source_closed:
        assert result.issues and "has been closed" in result.issues[0].reason
        assert manifest["discovery"]["status"] == "incomplete"
        assert "d1" not in manifest["documents"]
    else:
        assert manifest["documents"]["d1"]["status"] == ("saved" if saved else "failed")
    if saved:
        assert Path(result.documents[0].saved_path).read_bytes() == original
        assert calls == [path], "only the URL actually observed in the browser is requested"
    else:
        assert not list(tmp_path.rglob("*.pdf"))
        if body_error == "unrelated transport failure" or source_closed:
            assert calls == [], "unrelated errors must not trigger a speculative refetch"
    assert not list(tmp_path.rglob("*.part"))
    assert set(portal._ctx.pages) == {real_page, user_tab}
    assert not callbacks


def test_html_login_is_rejected_without_printing(portal, server):
    base, _, _ = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    with pytest.raises(PortalError, match="html_login"):
        _DocumentBrowser(portal).download(_PortalDocument("login", "Fake.pdf", "", base+"/login"))
    assert portal._ctx.pages == [portal._page]


@pytest.mark.parametrize("variant", ["javascript_anchor", "parent_handler", "icon", "section_ids_changed"])
def test_indexed_consent_order_download_without_angular_debug_scope_and_rerun_skip(portal, server, tmp_path, variant):
    """Hypothetical DOM variants around supplied case text; no live DOM claim."""
    from src.features._docket_files import _FilingBatch
    base, original, calls = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    html = (Path(__file__).parent / "fixtures/consent_order_document.html").read_text().replace("DOCUMENT_URL", base+"/redirect")
    if variant == "parent_handler":
        html = html.replace('href="javascript:void(0)" ', '')
    elif variant == "icon":
        html = html.replace('<a href="javascript:void(0)" ng-click="onLaunchDocumentViewerEvent(event)"', '<span')
        html = html.replace('</a>', '</span>')
    elif variant == "section_ids_changed":
        html = html.replace('id="case-events"', 'id="changed-events"')
    portal._page.set_content(html)
    assert portal._page.query_selector_all('img[ng-click*="onLaunchDocumentViewerEvent"]') == [], "the previous icon-only selector misses these controls"
    batch = _FilingBatch(); batch.process(portal, "21CVS002048-910", tmp_path / "CaseFiles")
    result = batch.report()
    assert result.saved == 1 and result.failed == 0
    assert Path(result.documents[0].saved_path).read_bytes() == original
    assert result.complete is (variant != "section_ids_changed")
    manifest = json.loads((tmp_path / "CaseFiles/.prose-case-files.json").read_text())
    assert manifest["discovery"]["status"] == ("incomplete" if variant == "section_ids_changed" else "complete")
    assert not (tmp_path / "CaseFiles").joinpath("javascript:void(0)").exists()
    before = calls.count("/document/original")
    # A fresh pass must find the same stable event-index identity without IDs
    # from Angular scope, and reuse the hash-verified original.
    again = _FilingBatch(); again.process(portal, "21CVS002048-910", tmp_path / "CaseFiles")
    assert again.report().already_present == 1 and again.report().saved == 0
    assert calls.count("/document/original") == before


def test_advertised_document_with_no_usable_control_has_durable_incomplete_ledger(portal, tmp_path):
    from src.features._docket_files import _FilingBatch
    portal._page.set_content('<section id="case-events"><div class="roa-event-info-event">A document is available. Click here to view the document.<p>Consent Order</p>Index # 1</div></section><section id="hearings"><div class="roa-pad-0"></div></section>')
    batch = _FilingBatch(); batch.process(portal, "21CVS002048-910", tmp_path / "CaseFiles")
    report = batch.report()
    assert not report.complete and report.saved == 0
    assert report.issues[0].reason == "advertised_document_control_missing"
    assert report.issues[0].diagnostics.expected == 1 and report.issues[0].diagnostics.actual == 0
    manifest = json.loads((tmp_path / "CaseFiles/.prose-case-files.json").read_text())
    assert manifest["discovery"]["status"] == "incomplete"
    assert manifest["discovery"]["issues"][0]["diagnostics"]["expected"] == 1


def test_unidentified_multiple_attachments_do_not_collapse_to_one_event_id(portal, tmp_path):
    from src.features._docket_files import _FilingBatch
    html = (Path(__file__).parent / "fixtures/consent_order_document.html").read_text()
    html = html.replace('</a>', '</a><button aria-label="A document is available. Click here to view the document.">Attachment</button>')
    portal._page.set_content(html)
    batch = _FilingBatch(); batch.process(portal, "C1", tmp_path / "CaseFiles")
    assert batch.report().saved == 0 and not batch.report().complete
    assert any(issue.reason == "missing_stable_document_identity" for issue in batch.report().issues)


def test_expired_link_is_failed_then_rediscovered_without_reusing_stale_url(portal, server, tmp_path):
    from src.features._docket_files import _FilingBatch
    base, data, _ = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    def markup(token):
        return f'<section id="case-events"><div class="roa-event-info-event"><a href="{base}/document/123?token={token}">View the document</a></div></section><section id="hearings"><div class="roa-pad-0"></div></section>'
    portal._page.set_content(markup("expired"))
    failed = _FilingBatch(); failed.process(portal, "C1", tmp_path / "CaseFiles")
    assert failed.report().failed == 1 and not failed.report().complete
    portal._page.set_content(markup("fresh"))
    retried = _FilingBatch(); retried.process(portal, "C1", tmp_path / "CaseFiles")
    assert retried.report().saved == 1 and retried.report().complete
    assert retried.report().documents[0].document_id == failed.report().documents[0].document_id
    assert "token=" not in (tmp_path / "CaseFiles/.prose-case-files.json").read_text()


def test_interrupted_authenticated_response_is_failed_and_independent_document_continues(portal, server, tmp_path):
    from src.features._docket_files import _FilingBatch
    base, _, _ = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    portal.iter_documents = lambda *args: iter([
        _PortalDocument("broken", "Broken.pdf", "", base+"/document/interrupted"),
        _PortalDocument("good", "Original.pdf", "", base+"/document/original")])
    batch = _FilingBatch(); batch.process(portal, "C1", tmp_path / "CaseFiles")
    assert batch.report().failed == 1 and batch.report().saved == 1
    assert not batch.report().complete and not list(tmp_path.rglob("*.part"))


_PAGED = r'''<section id="case-events"><button aria-controls="events" aria-expanded="false" onclick="setTimeout(()=>{this.setAttribute('aria-expanded','true');render(1)},20)">Expand</button><div id="events"></div></section><section id="hearings"><div class="roa-pad-0"></div></section><script>
let index=1; const handlers=[];
const ds={page:()=>index,pageSize:()=>2,total:()=>1,view:()=>Array.from({length:index===1?2:1})};
const widget={dataSource:ds,bind:(_,fn)=>handlers.push(fn),unbind:(_,fn)=>handlers.splice(handlers.indexOf(fn),1)};
window.jQuery=el=>({data:()=>el.id==='events'?{kendoGrid:widget}:{}});
window.angular={element:el=>({scope:()=>({event:{EventId:el.dataset.doc,DocumentId:el.dataset.doc}})})};
function render(i){index=i;const root=document.getElementById('events');root.replaceChildren();
 for(const id of (i===1?['one','attachment']:['three'])) {
 const row=document.createElement('div');row.className='roa-event-info-event';
 row.innerHTML=`<img data-doc="${id}" title="same.pdf" ng-click="onLaunchDocumentViewerEvent(event)">`;
 root.append(row);}
 const pager=document.createElement('div');pager.className='k-pager-wrap';
 pager.innerHTML=`<span class="k-state-selected" aria-current="page" data-page="${i}">${i}</span><span class="k-pager-info">${i===1?'1 - 2':'3 - 3'} of 3 items</span><a title="Go to the next page" class="${i===2?'k-state-disabled':''}">Next</a>`;
 pager.querySelector('a').onclick=()=>setTimeout(()=>{render(2);handlers.slice().forEach(fn=>fn())},20);root.append(pager);}
</script>'''


def test_lazy_section_nested_event_pages_multiple_documents_attachments_and_stable_ids(portal):
    portal._page.set_content(_PAGED)
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert len(docs) == 3 and len(set(d.identity for d in docs)) == 3
    assert all(d.filename == "same.pdf" for d in docs)
    portal._page.set_content(_PAGED)
    assert [d.identity for d in _DocumentBrowser(portal).iter_case("C1")] == [d.identity for d in docs]


def test_unrecognized_document_pagination_reports_partial_discovery(portal):
    portal._page.set_content(_PAGED)
    portal._page.evaluate("document.getElementById('case-events').insertAdjacentHTML('beforeend','<button ng-click=\"loadMore()\">More</button>')")
    docs = []
    with pytest.raises(IncompleteCollectionError, match="unverified_document_pagination"):
        docs.extend(_DocumentBrowser(portal).iter_case("C1"))
    assert len(docs) == 3


_MATERIAL = r"""<section id="case-events"><div id="events"></div><md-content class="md-pagination">
<button ng-click="selectPage(1)">First</button><button ng-click="selectPage(page - 1)">Previous</button>
<button ng-click="selectPage(page.number)" data-n="1">1</button><button ng-click="selectPage(page.number)" data-n="2">2</button>
<button ng-click="selectPage(page.number)" data-n="3">3</button>
<button id="next" ng-click="selectPage(page + 1)">Next</button><button ng-click="selectPage(totalPages)">Last</button>
</md-content></section><section id="hearings"><div class="roa-pad-0"></div></section><script>
const pages=PAGES; let current=1;
window.angular={element:el=>({scope:()=>({event:{EventId:el.dataset.doc,DocumentId:el.dataset.doc}})})};
function render(i){current=i;const root=document.getElementById('events');root.replaceChildren();
 for(const id of pages[i-1]){const row=document.createElement('div');row.className='roa-event-info-event';
  row.innerHTML=`<img data-doc="${id}" title="${id}.pdf" ng-click="onLaunchDocumentViewerEvent(event)"> Event ${id} Index # ${id.charCodeAt(0)}`;root.append(row);}
 for(const b of document.querySelectorAll('[data-n]')) b.classList.toggle('md-primary',Number(b.dataset.n)===i);
 document.getElementById('next').disabled=i===pages.length;}
document.getElementById('next').onclick=()=>MOVE;
render(1);
</script>"""
_MOVE = "setTimeout(()=>render(current+1),20)"


def material(pages, move=_MOVE):
    return _MATERIAL.replace("PAGES", json.dumps(pages)).replace("MOVE", move)


def test_material_pager_is_walked_page_by_page_and_every_filing_found(portal):
    portal._page.set_content(material([["a", "b"], ["c", "d"], ["e"]]))
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.filename for d in docs] == ["a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"]


def test_material_pager_that_never_moves_is_incomplete_and_keeps_page_one(portal, monkeypatch):
    from src.features import _docket_documents as documents_module
    real = documents_module._MaterialPager
    monkeypatch.setattr(documents_module, "_MaterialPager", lambda *a: real(*a, timeout_ms=300))
    portal._page.set_content(material([["a", "b"], ["c"]], move="0"))
    docs = []
    with pytest.raises(IncompleteCollectionError, match="navigation_timeout") as caught:
        docs.extend(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.filename for d in docs] == ["a.pdf", "b.pdf"]
    evidence = caught.value.diagnostics  # the page as it was when the wait gave up
    assert evidence.actual == 2 and evidence.pager_total == 1 and evidence.listing_kind == "events"


def test_material_pager_landing_on_the_wrong_page_is_incomplete(portal, monkeypatch):
    from src.features import _docket_documents as documents_module
    real = documents_module._MaterialPager
    monkeypatch.setattr(documents_module, "_MaterialPager", lambda *a: real(*a, timeout_ms=300))
    portal._page.set_content(material([["a", "b"], ["c", "d"], ["e"]], move="setTimeout(()=>render(3),20)"))
    with pytest.raises(IncompleteCollectionError, match="navigation_timeout"):
        list(_DocumentBrowser(portal).iter_case("C1"))


def test_material_pager_short_page_before_the_last_is_incomplete(portal):
    portal._page.set_content(material([["a", "b"], ["c"], ["d"]]))
    docs = []
    with pytest.raises(IncompleteCollectionError, match="document_row_count_mismatch"):
        docs.extend(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.filename for d in docs] == ["a.pdf", "b.pdf", "c.pdf"]


def test_material_pager_does_not_excuse_another_unrecognised_pager(portal):
    portal._page.set_content(material([["a", "b"], ["c"]]))
    portal._page.evaluate("document.getElementById('case-events').insertAdjacentHTML('beforeend','<button ng-click=\"loadMore()\">More</button>')")
    with pytest.raises(IncompleteCollectionError, match="unverified_document_pagination"):
        list(_DocumentBrowser(portal).iter_case("C1"))


def card(pages, count, pager=True):
    """The live layout: a title bar and md-card-content in one md-card, with the portal's own event total."""
    html = material(pages)
    html = html.replace('<section id="case-events">', '<md-card><md-toolbar class="roa-section-header" id="case-events"></md-toolbar><md-card-content>', 1)
    html = html.replace('</md-content></section>', '</md-content></md-card-content></md-card>', 1)
    html = html.replace("window.angular={element:el=>({scope:()=>({event:",
                        "window.angular={element:el=>({scope:()=>({roaSection:{eventInfo:{Count:%d}},event:" % count, 1)
    if not pager:
        html = re.sub(r'<md-content class="md-pagination">.*?</md-content>', '', html, count=1, flags=re.S)
        html = html.replace("document.getElementById('next').disabled=i===pages.length;", "")
        html = html.replace("document.getElementById('next').onclick=()=>setTimeout(()=>render(current+1),20);", "")
    return html


def test_event_total_matching_the_pages_read_is_complete(portal):
    portal._page.set_content(card([["a", "b"], ["c", "d"], ["e"]], 5))
    assert len(list(_DocumentBrowser(portal).iter_case("C1"))) == 5


def test_pager_drawn_after_the_rows_is_waited_for_and_every_page_read(portal):
    html = card([["a", "b"], ["c", "d"], ["e"]], 5)
    html = html.replace("document.getElementById('next')", "nav.querySelector('#next')")
    html = html.replace("const pages=", "const nav=document.querySelector('md-content.md-pagination'); nav.remove();"
                        "setTimeout(()=>{document.querySelector('md-card-content').append(nav);render(current)},600);const pages=", 1)
    portal._page.set_content(html)
    assert len(list(_DocumentBrowser(portal).iter_case("C1"))) == 5


def test_no_pager_but_the_portal_reports_more_events_is_incomplete(portal):
    # Bannon 26CV026858-910: 50 rows drawn, no pager seen, portal total 65.
    portal._page.set_content(card([["a", "b"]], 5, pager=False))
    docs = []
    with pytest.raises(IncompleteCollectionError, match="document_event_total_mismatch"):
        docs.extend(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.filename for d in docs] == ["a.pdf", "b.pdf"]


def test_pager_walk_that_reads_fewer_events_than_the_portal_total_is_incomplete(portal, monkeypatch):
    from src.features import _docket_documents as documents_module
    real = documents_module._MaterialPager
    monkeypatch.setattr(documents_module, "_MaterialPager", lambda *a: real(*a, timeout_ms=300))
    portal._page.set_content(card([["a", "b"], ["c", "d"], ["e"]], 6))
    # The portal says 6 events, so page 3 must show 2 rows; it shows 1 and the case is incomplete.
    with pytest.raises(IncompleteCollectionError, match="navigation_timeout|document_event_total_mismatch"):
        list(_DocumentBrowser(portal).iter_case("C1"))


def test_stalled_event_pagination_retains_originals_and_resumes(portal, tmp_path, monkeypatch):
    from src.features import _docket_documents as documents_module
    from src.features._docket_files import _FilingBatch
    from src.features._docket_pagination import _ScopedPager
    real_pager = _ScopedPager
    monkeypatch.setattr(documents_module, "_ScopedPager", lambda *args, **kwargs: real_pager(*args, **kwargs, timeout_ms=300))
    portal._page.set_content(_PAGED)
    portal._page.evaluate("render(1); document.querySelector('[aria-controls]').setAttribute('aria-expanded','true'); document.querySelector('#events a').onclick=()=>{}")
    portal.download_document = lambda document, stop: _DocumentPayload(_simple_pdf([document.identity]), "Original.pdf", "application/pdf")
    batch = _FilingBatch()
    batch.process(portal, "C1", tmp_path / "CaseFiles")
    report = batch.report()
    assert report.saved == 2 and not report.complete
    assert report.issues[0].reason == "navigation_timeout"
    assert len(list(tmp_path.rglob("*.pdf"))) == 2
    ledger = tmp_path / "CaseFiles/.prose-case-files.json"
    discovery = json.loads(ledger.read_text())["discovery"]
    assert discovery["status"] == "incomplete"
    assert discovery["documents_observed"] == 2
    assert discovery["issues"][0]["reason"] == report.issues[0].reason
    originals = {Path(doc.saved_path): Path(doc.saved_path).read_bytes() for doc in report.documents}

    portal._page.set_content(_PAGED)
    resumed = _FilingBatch()
    resumed.process(portal, "C1", tmp_path / "CaseFiles")
    result = resumed.report()
    assert (result.saved, result.already_present, result.failed) == (1, 2, 0)
    assert result.complete and not result.issues
    assert len(list(tmp_path.rglob("*.pdf"))) == 3
    assert all(path.read_bytes() == data for path, data in originals.items())
    manifest = json.loads(ledger.read_text())
    assert manifest["discovery"]["status"] == "complete"
    assert manifest["discovery"]["documents_observed"] == 3
    assert manifest["discovery"]["issues"] == []
    assert set(manifest["documents"]) == {doc.document_id for doc in result.documents}


def test_cancel_during_event_pagination_retains_completed_files(portal, tmp_path):
    from src.features._docket_files import _FilingBatch
    portal._page.set_content(_PAGED)
    portal._page.evaluate("() => {render(1); document.querySelector('[aria-controls]').setAttribute('aria-expanded','true'); document.querySelector('#events a').onclick=()=>{window.navigating=true};}")
    portal.download_document = lambda document, stop: _DocumentPayload(_simple_pdf([document.identity]), "Original.pdf", "application/pdf")
    batch = _FilingBatch()
    with pytest.raises(SearchAbortedError):
        batch.process(portal, "C1", tmp_path / "CaseFiles", stop=lambda: portal._page.evaluate("!!window.navigating"))
    assert batch.report(False).saved == 2
    assert len(list(tmp_path.rglob("*.pdf"))) == 2


def test_blob_viewer_returns_original_bytes(portal):
    data = _simple_pdf(["blob original"])
    url = portal._page.evaluate("data=>URL.createObjectURL(new Blob([new Uint8Array(data)],{type:'application/pdf'}))", list(data))
    payload = _DocumentBrowser(portal)._viewer_document(portal._page, url, "Original.pdf", None)
    assert payload.data == data
    _validate_document(payload)


def test_identity_excludes_expiring_signatures_but_distinguishes_attachments():
    assert _identity({"href":"https://portal/document/123?token=a"}) == _identity({"href":"https://portal/document/123?token=b"})
    assert _identity({"href":"https://portal/view?documentId=123"}) != _identity({"href":"https://portal/view?documentId=124"})
    assert not _identity({"href":"https://portal/view?token=a"})
    assert _identity({"identity":{"event.DocumentId":"123", "event.EventId":"old"}}) == _identity({"href":"https://portal/view?documentId=123&token=new"})
    assert not _identity({"href":"https://portal/document/DisplayDoc?token=a"})


@pytest.mark.parametrize("payload", [
    _DocumentPayload(b"<html>CAPTCHA</html>", "x.pdf", "application/octet-stream"),
    _DocumentPayload(b"%PDF-1.4\npartial", "x.pdf", "application/pdf"),
    _DocumentPayload(b"PK\x03\x04partial", "x.docx"),
    _DocumentPayload(b"abc", "x.dat", expected_size=5),
])
def test_invalid_and_interrupted_content_never_published(tmp_path, payload):
    with _CaseFileStore(tmp_path / "CaseFiles", "C1") as store:
        with pytest.raises(PortalError):
            store.save(_PortalDocument("d", "x", ""), payload, None)
    assert not list(tmp_path.rglob("*.part"))
    assert not list(tmp_path.rglob("*.pdf"))


def test_atomic_cancellation_cleans_only_owned_staging_and_preserves_original_format(tmp_path):
    folder = tmp_path / "CaseFiles"; folder.mkdir()
    user = folder / "user.part"; user.write_bytes(b"mine")
    with _CaseFileStore(folder, "C1") as store:
        with pytest.raises(SearchAbortedError):
            store.save(_PortalDocument("d", "../report.txt", ""), _DocumentPayload(b"original text", "report.txt", "text/plain"), lambda: True)
        assert not (folder / "report.txt").exists()
        entry = store.save(_PortalDocument("d", "../report.txt", ""), _DocumentPayload(b"original text", "report.txt", "text/plain"), None)
        assert (folder / entry["saved_filename"]).read_bytes() == b"original text"
        assert entry["saved_filename"].endswith(".txt")
    assert user.read_bytes() == b"mine"


@pytest.mark.parametrize("data", [b"", b"[]", b"{}", b"foreign"])
def test_foreign_manifest_never_overwritten(tmp_path, data):
    path = tmp_path / ".prose-case-files.json"; path.write_bytes(data)
    from contracts import StorageError
    with pytest.raises(StorageError):
        with _CaseFileStore(tmp_path, "C1"):
            pass
    assert path.read_bytes() == data


def test_attorney_bar_search_two_party_pages_inner_pages_downloads_all_originals(portal, server, tmp_path):
    from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionDocketSearcher
    from contracts import SearchMode, SearchParams
    base, original, calls = server
    portal._ctx.add_cookies([{"name":"portal", "value":"authenticated", "url":base}])
    def entry(n):
        return {"n":f"C{n}", "url":base+f"/case/C{n}"}
    parties = [party(str(i), [entry(i % 6)]) for i in range(15)]
    parties[0] = party("0", [entry(0), entry(1)], [entry(2)])
    load(portal._page, [parties[:10], parties[10:]])
    portal.connect = lambda on_captcha: None
    portal._case_portal = None  # this test supplies one synthetic page, not a CDP browser
    portal.close = lambda: None
    def search(params, on_progress=None, stop=None):
        assert params.bar_number == "12345" and not params.case_number
        result = portal._collect_all_rows(portal._page, on_progress, stop)
        portal._rows = {r.case_number:r for r in result.rows}
        return result
    portal.search = search
    portal._open_case = lambda number: portal._page.goto(portal._rows[number].data_url)
    portal.print_docket = lambda number: _simple_pdf(["Register of Actions", number])
    db = tmp_path / "test.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1000)
    cases = ProductionCaseRegistry(db, auth)
    searcher = ProductionDocketSearcher(db, auth, cases, portal=portal)
    try:
        auth.register("alice", "correct horse"); session = auth.login("alice", "correct horse")
        case = cases.create_case(session, "20CVD006144-590")
        saved = searcher.save_search(session, case.id, "attorney", SearchParams(SearchMode.ATTORNEY, bar_number="12345"))
        result = searcher.print_dockets(session, case.id, saved.id, str(tmp_path))
        assert result.saved == 6 and result.filings.saved == 6 and result.filings.complete
        assert len(list(tmp_path.glob("Case No. */Case Events/*.pdf"))) == 6
        assert all(Path(d.saved_path).read_bytes() == original for d in result.filings.documents)
    finally:
        searcher._close(); cases._close(); auth._close()


def test_event_rows_give_date_type_and_description(portal):
    from src.features._docket_documents import _DOCUMENTS_JS
    portal._page.set_content((Path(__file__).parent / "fixtures/roa_event_rows.html").read_text())
    docs = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#case-events", "stamp": "t"})["documents"]
    assert [(d["event_date"], d["event_type"], d["event_description"]) for d in docs] == [
        ("10/10/2025", "Amended Pleading", "Motion to Show Cause"),
        ("10/10/2025", "Motion to Show Cause", ""),
        ("09/08/2025", "Motion for Change of Venue", "Randolph County, North Carolina"),
        ("04/22/2025", "Injunction", ""),
    ]
    titles = [d.title for d in _DocumentBrowser._documents(
        {"documents": docs, "advertised": len(docs)}, "#case-events", 1, [])]
    assert titles == ["2025-10-10 Amended Pleading - Motion to Show Cause", "2025-10-10 Motion to Show Cause",
                      "2025-09-08 Motion for Change of Venue - Randolph County, North Carolina", "2025-04-22 Injunction"]


@pytest.mark.parametrize("args,title", [
    (("08/05/2024", "Order", ""), "2024-08-05 Order"),
    (("07/22/2024", "Petition", "Petition to Appoint Trustee"), "2024-07-22 Petition to Appoint Trustee"),
    (("04/07/2025", "Civil Summons", "Civil Summons"), "2025-04-07 Civil Summons"),
    (("4/7/2025", "Return of Service - Unserved", "SHFF"), "2025-04-07 Return of Service - Unserved - SHFF"),
    (("", "Order", "x"), ""),
    (("08/05/2024", "", ""), ""),
])
def test_event_title(args, title):
    from src.features._docket_files import _event_title
    assert _event_title(*args) == title


def test_filename_uses_event_title_and_falls_back_without_hash():
    from src.features._docket_files import _filename
    assert _filename("doc.pdf", "2025-09-08 Motion: Venue / Randolph?", "application/pdf") == "2025-09-08 Motion_ Venue _ Randolph_.pdf"
    assert _filename("", "2024-08-05 Order", "application/pdf") == "2024-08-05 Order.pdf"
    assert _filename("Complaint.pdf", "", "application/pdf") == "Complaint.pdf"
    assert _filename("", "", "application/pdf") == "Document.pdf"
    assert _filename("CON.pdf", "", "application/pdf") == "_CON.pdf"
    assert len(_filename("x.pdf", "2024-08-05 " + "y" * 300, "application/pdf")) == 154


def test_same_event_name_gets_version_suffix_and_old_names_are_renamed(tmp_path):
    folder = tmp_path / "Case No. C1"
    pdf = _simple_pdf(["filing"])
    with _CaseFileStore(folder, "C1") as store:
        first = store.save(_PortalDocument("a", "x", "", title="2025-04-22 Injunction"), _DocumentPayload(pdf, "", "application/pdf"), None)
        second = store.save(_PortalDocument("b", "x", "", title="2025-04-22 Injunction"), _DocumentPayload(pdf, "", "application/pdf"), None)
        old = store.save(_PortalDocument("c", "Document", ""), _DocumentPayload(pdf, "", "application/pdf"), None)
        hearing = store.save(_PortalDocument("h", "x", "", title="2025-04-21 Order", section="#hearings"),
                             _DocumentPayload(pdf, "", "application/pdf"), None)
    assert (first["saved_filename"], second["saved_filename"], old["saved_filename"], hearing["saved_filename"]) == (
        "Case Events/2025-04-22 Case No. C1 Injunction.pdf", "Case Events/2025-04-22 Case No. C1 Injunction v02.pdf",
        "Case Events/Document.pdf", "Hearings/Notices & Orders/2025-04-21 Case No. C1 Order.pdf")
    with _CaseFileStore(folder, "C1") as store:
        renamed = store.rename(_PortalDocument("c", "Document", "", title="2024-08-05 Order"), store.verified("c"))
        # Already-versioned names under the right event name are left alone.
        assert store.rename(_PortalDocument("b", "x", "", title="2025-04-22 Injunction"), store.verified("b")) == store.verified("b")
    assert renamed["saved_filename"] == "Case Events/2024-08-05 Case No. C1 Order.pdf"
    assert (folder / "Case Events/2024-08-05 Case No. C1 Order.pdf").read_bytes() == pdf
    assert not (folder / "Case Events/Document.pdf").exists()
    with _CaseFileStore(folder, "C1") as store:
        assert store.verified("c")["saved_filename"] == "Case Events/2024-08-05 Case No. C1 Order.pdf"
        # Paths that leave the case folder are never trusted.
        for bad in ("../x.pdf", "/abs.pdf", "a\\b.pdf", "a/b/c/d.pdf", ""):
            assert store._inside(bad) is None


def test_document_rows_in_case_file_index_with_event_fields(tmp_path):
    import csv
    from src.features._docket_files import _CaseFileIndex, _CaseInfo, _FilingBatch
    pdf = _simple_pdf(["filing"])
    doc = _PortalDocument("d1", "x", "", title="2025-10-10 Amended Pleading - Motion to Show Cause",
                          event_date="10/10/2025", event_index="20", created="10/10/2025 8:16 AM",
                          filed_by="Attorney Dant, Taylor Morgan; Defendant Dant, Taylor", officer="")

    class Portal:
        def iter_documents(self, number, on_progress=None, stop=None):
            yield doc

        def download_document(self, document, stop=None):
            return _DocumentPayload(pdf, "", "application/pdf")

    index = tmp_path / "Case File Index.csv"
    case = _CaseInfo("Wake", "The North Carolina State Bar VS Taylor Morgan Dant", "https://portal/case")
    _FilingBatch(_CaseFileIndex(index)).process(Portal(), "25CV011675-910", tmp_path / "Case No. 25CV011675-910", case=case)
    _FilingBatch(_CaseFileIndex(index)).process(Portal(), "25CV011675-910", tmp_path / "Case No. 25CV011675-910", case=case)
    with index.open(encoding="utf-8-sig", newline="") as source:
        (row,) = list(csv.DictReader(source))  # the second run found it present: no duplicate row
    assert {k: row[k] for k in ("CaseNumber", "County", "Caption", "Category", "EventDate", "EventIndex",
                                "Description", "CreatedDateTime", "FilingParty", "SourceUrl")} == {
        "CaseNumber": "25CV011675-910", "County": "Wake", "Caption": "The North Carolina State Bar VS Taylor Morgan Dant",
        "Category": "Case Event", "EventDate": "10/10/2025", "EventIndex": "20",
        "Description": "Amended Pleading - Motion to Show Cause", "CreatedDateTime": "10/10/2025 8:16 AM",
        "FilingParty": "Attorney Dant, Taylor Morgan; Defendant Dant, Taylor", "SourceUrl": "https://portal/case"}
    assert Path(row["LocalPath"]).name == "2025-10-10 Case No. 25CV011675-910 Amended Pleading - Motion to Show Cause.pdf"


def test_locked_case_file_index_is_an_issue_and_the_row_is_retried(tmp_path, monkeypatch):
    import csv
    from contracts import StorageError
    from src.features._docket_files import _CaseFileIndex, _FilingBatch
    doc = _PortalDocument("d1", "x", "", title="2024-08-05 Order")

    class Portal:
        def iter_documents(self, number, on_progress=None, stop=None):
            yield doc

        def download_document(self, document, stop=None):
            return _DocumentPayload(_simple_pdf(["o"]), "", "application/pdf")

    index = _CaseFileIndex(tmp_path / "Case File Index.csv")
    real = _CaseFileIndex.append
    monkeypatch.setattr(_CaseFileIndex, "append", lambda self, row: (_ for _ in ()).throw(StorageError("case_file_index:locked")))
    first = _FilingBatch(index); first.process(Portal(), "C1", tmp_path / "Case No. C1")
    assert first.report().saved == 1 and not first.report().complete
    assert first.report().issues[0].reason == "case_file_index:locked"
    monkeypatch.setattr(_CaseFileIndex, "append", real)
    second = _FilingBatch(index); second.process(Portal(), "C1", tmp_path / "Case No. C1")
    assert second.report().already_present == 1 and second.report().complete
    with (tmp_path / "Case File Index.csv").open(encoding="utf-8-sig", newline="") as source:
        assert len(list(csv.DictReader(source))) == 1


_GROWING_EVENTS = """<section id="case-events"></section><section id="hearings"><div class="roa-pad-0"></div></section>
<script>
let n = 0;
const add = () => {
    n += 1;
    const row = document.createElement('div'); row.className = 'roa-event-info-event';
    row.innerHTML = '<div>10/0' + (n % 9 + 1) + '/2025</div><a href="javascript:void(0)" ng-click="onLaunchDocumentViewerEvent(event)">' +
        '<img alt="A document is available. Click here to view the document."></a><div>Motion ' + n + '</div><div>Index # ' + n + '</div>';
    document.getElementById('case-events').appendChild(row);
};
add();
const timer = setInterval(() => {
    add();
    if (n >= LIMIT) {
        clearInterval(timer);
        const end = document.createElement('div'); end.innerHTML = '<h3>Financial Information</h3>';
        document.body.appendChild(end);
    }
}, 300);
</script>"""


def _waiting_portal(portal, extra, cap, quiet=0.5):
    portal._SETTLE_EXTRA_S, portal._SETTLE_MAX_S, portal._SETTLE_POLL_S = extra, cap, 0.05
    portal._SETTLE_QUIET_S = quiet
    portal._open_case = lambda number: setattr(portal, "_case_settled", portal._wait_for_case_page())
    return portal


def test_documents_wait_for_financial_information_then_extra_time(portal):
    """Tyler renders Case Events in batches; Financial Information comes last."""
    import time
    _waiting_portal(portal, extra=0.5, cap=10)
    portal._page.set_content(_GROWING_EVENTS.replace("LIMIT", "6"))
    started = time.monotonic()
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert len(docs) == 6 and docs[-1].title.endswith("Motion 6")
    assert time.monotonic() - started >= 1.5 + 0.5  # five more batches, then the extra wait


def test_case_page_without_financial_information_is_incomplete_and_not_printed(portal):
    from src.features.docket import PortalError as DocketPortalError
    _waiting_portal(portal, extra=0, cap=1.0)
    portal._page.set_content(_GROWING_EVENTS.replace("LIMIT", "100000"))
    with pytest.raises(IncompleteCollectionError) as caught:
        list(_DocumentBrowser(portal).iter_case("C1"))
    assert caught.value.reason == "case_page_not_settled"
    with pytest.raises(DocketPortalError, match="case_page_not_settled"):
        portal._do_print_docket("C1")


def test_case_without_financial_information_settles_once_the_page_stops_changing(portal):
    """Live: 21CVS002048-910 has no fees, so no Financial Information section;
    its page ends at Dispositions and must still be read and printed."""
    import time
    _waiting_portal(portal, extra=0, cap=10, quiet=0.6)
    page = (_GROWING_EVENTS.replace("LIMIT", "5")
            .replace("<h3>Financial Information</h3>", "<h3>Dispositions</h3>")
            .replace('<section id="case-events">', '<md-toolbar class="roa-section-header"></md-toolbar><section id="case-events">'))
    portal._page.set_content(page)
    started = time.monotonic()
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert len(docs) == 5 and docs[-1].title.endswith("Motion 5")
    assert time.monotonic() - started >= 1.2 + 0.6  # four more batches, then the quiet window


def test_case_with_no_hearings_is_complete_once_the_page_settles(portal):
    """Live: 21CVS016535-910 and three other Bannon cases have no hearings, so
    the page has no Hearings section. That is not a section that failed to load."""
    _waiting_portal(portal, extra=0, cap=10)
    portal._page.set_content(_GROWING_EVENTS.replace("LIMIT", "3")
                             .replace('<section id="hearings"><div class="roa-pad-0"></div></section>', ""))
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.title.split()[-1] for d in docs] == ["1", "2", "3"]


def test_missing_case_events_is_still_incomplete(portal):
    _waiting_portal(portal, extra=0, cap=10)
    portal._page.set_content('<section id="hearings"><div class="roa-pad-0"></div></section>'
                             '<div><h3>Financial Information</h3></div>')
    with pytest.raises(IncompleteCollectionError) as caught:
        list(_DocumentBrowser(portal).iter_case("C1"))
    assert (caught.value.scope, caught.value.reason) == ("#case-events", "document_section_missing")


def test_no_hearings_section_on_an_unsettled_page_is_still_incomplete(portal):
    _waiting_portal(portal, extra=0, cap=1.0)
    portal._page.set_content(_GROWING_EVENTS.replace("LIMIT", "100000")
                             .replace('<section id="hearings"><div class="roa-pad-0"></div></section>', ""))
    with pytest.raises(IncompleteCollectionError) as caught:
        list(_DocumentBrowser(portal).iter_case("C1"))
    assert caught.value.reason == "case_page_not_settled"


def test_live_layout_rows_beside_the_section_title_bar_are_found(portal):
    """Live portal: #case-events is the title bar; rows are in its sibling card content."""
    from src.features._docket_documents import _DOCUMENTS_JS
    from src.features.docket import _ROA_SECTION_READY
    portal._page.set_content((Path(__file__).parent / "fixtures/roa_live_layout.html").read_text())
    assert portal._page.query_selector(_ROA_SECTION_READY.format(sec="#case-events"))
    assert portal._page.query_selector(_ROA_SECTION_READY.format(sec="#hearings"))
    docs = list(_DocumentBrowser(portal).iter_case("25CV011675-910"))
    assert [d.title for d in docs] == ["2025-10-10 Amended Pleading - Motion to Show Cause"]
    snapshot = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#case-events", "stamp": "x"})
    assert not any("ncrypted" in key for key in snapshot["documents"][0]["identity"])


def test_event_rows_give_catalog_fields(portal):
    from src.features._docket_documents import _DOCUMENTS_JS
    portal._page.set_content((Path(__file__).parent / "fixtures/roa_event_rows.html").read_text())
    docs = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#case-events", "stamp": "t"})["documents"]
    first, injunction = docs[0], docs[3]
    assert (first["event_created"], first["event_filed_by"], first["event_index"]) == (
        "10/10/2025 8:16 AM", "Attorney Dant, Taylor Morgan", "20")
    assert (injunction["event_type"], injunction["event_officer"]) == ("Injunction", "HICKS, GEORGE R, III")
    assert injunction["event_filed_by"] == "Plaintiff The North Carolina State Bar"


def test_document_pause_is_short_but_page_pause_keeps_its_range(monkeypatch):
    import random
    ranges = []
    monkeypatch.setattr(random, "uniform", lambda a, b: ranges.append((a, b)) or 0)
    slow = _PlaywrightPortal("unused", delay_range=(5.0, 10.0))
    slow._pages_opened = 1
    slow._pause_document()
    slow._pause()
    assert ranges == [(1.0, 2.0), (5.0, 10.0)]
    ranges.clear()
    off = _PlaywrightPortal("unused", delay_range=(0, 0))
    off._pause_document()
    assert ranges == []


_REAL_VIEWER_URL = ("https://portal-nc.tylertech.cloud/Portal/DocumentViewer/DisplayDoc?documentID=79C46736A0F4EF2765001CFE8C2DB0CA"
                    "&caseNum=24CV001288-910&locationId=101092001&caseId=36294484&docTypeId=1418&isVersionId=false&docType=Public"
                    "&docName=2024%2001%2018%20Certificate%20of%20Service%20of%20Consent%20Order%20(24CV001288-910).pdf"
                    "&eventName=Certificate%20of%20Service")


def test_viewer_url_matches_the_address_the_portal_builds_on_click():
    from src.features._docket_documents import _viewer_url
    parts = {"document_id": "79C46736A0F4EF2765001CFE8C2DB0CA", "node_id": 101092001, "case_id": 36294484,
             "doc_type_id": 1418, "is_version_id": False, "doc_type": "Public",
             "doc_name": "2024 01 18 Certificate of Service of Consent Order (24CV001288-910).pdf",
             "event_name": "Certificate of Service"}
    assert _viewer_url("https://portal-nc.tylertech.cloud/Portal", "24CV001288-910", parts) == _REAL_VIEWER_URL
    assert _viewer_url("https://portal-nc.tylertech.cloud/Portal", "24CV001288-910", None) == ""
    assert _viewer_url("", "24CV001288-910", dict(parts, document_id="")) == ""


def test_viewer_parts_follow_the_portal_rule_for_current_and_older_versions(portal):
    """documentID is the fragment id for the current version, else the version id (portal rt())."""
    from src.features._docket_documents import _DOCUMENTS_JS
    portal._page.set_content("""<div id="case-events"><div class="roa-event-info-event">
      <img id="a" ng-click="onLaunchDocumentViewerEvent(intent, doc, version, {contextType:'event', context:event})" title="x">
      <img id="b" ng-click="onLaunchDocumentViewerEvent(intent, doc, version, {contextType:'event', context:event})" title="y">
    </div></div><script>
    const doc={DocumentID:5, DocumentName:'n.pdf', DocumentTypeID:{CodeID:1418, Description:'Public'},
      ParentLinks:[{ParentTypeID:'2',ParentID:9,NodeID:8},{ParentTypeID:'1',ParentID:36294484,NodeID:101092001}]};
    const cur={IsCurrentVersion:true, EncryptedDocumentVersionID:'VER1', DocumentFragments:[{EncryptedDocumentFragmentID:'FRAG1'}]};
    const old={IsCurrentVersion:false, EncryptedDocumentVersionID:'VER2', DocumentFragments:[{EncryptedDocumentFragmentID:'FRAG2'}]};
    const event={Event:{TypeId:{Description:'Order'}}};
    const maps={a:{intent:1,doc,version:cur,event}, b:{intent:1,doc,version:old,event}};
    window.angular={element:el=>({scope:()=>({event, $eval:k=>maps[el.id][k]})})};
    </script>""")
    docs = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#case-events", "stamp": "t"})["documents"]
    viewers = {d["filename"]: d["viewer"] for d in docs}
    assert viewers["x"]["document_id"] == "FRAG1" and viewers["x"]["is_version_id"] is False
    assert viewers["y"]["document_id"] == "VER2" and viewers["y"]["is_version_id"] is True
    assert viewers["x"]["case_id"] == 36294484 and viewers["x"]["node_id"] == 101092001
    assert viewers["x"]["event_name"] == "Order" and viewers["x"]["doc_type"] == "Public"



# Shape of 20CVD006144-590 (live, read-only, 2026-10-20): a hearing row has one
# icon that opens the document selector; its documents are event.Event.Documents.
_HEARING_CASE = """<md-card><md-toolbar id="case-events" class="roa-section-header"></md-toolbar><md-card-content>
  <div class="roa-event-info-event">10/10/2025<img data-kind="filing" title="A document is available. Click here to view the document."
    ng-click="$scope.onLaunchDocumentViewerEvent(intent, doc, version, {contextType: 'event', context: event})">
    <div>Order</div><div>Index # 1</div></div>
</md-card-content></md-card>
<md-card><md-toolbar id="hearings" class="roa-section-header"></md-toolbar><md-card-content>
  <div class="roa-pad-0 roa-event-info roa-event-info-hearing-event"><div>01/07/2026</div>
    <img data-kind="hearing" class="roa-icon roa-clickable" ng-click="$scope.onLaunchDocumentSelectorEvent(event)"
      title="Documents are available. Click here to view the documents." role="button">
    <div>Calendar Setting Conference (11:00 AM) (Judicial Officer: CULLER, JENA P)</div>
    <div>RULE 60 MOTION</div></div>
</md-card-content></md-card><script>
const hdoc=(id, n)=>({DocumentID:id, DocumentName:'AOC-G-141 notice of hearing', NotForPublicViewFlag:'0',
  DocumentTypeID:{CodeID:'6', Description:'Forms'},
  DocumentVersion:{IsCurrentVersion:false, EncryptedDocumentVersionID:'OLDVER'+n},
  DocumentVersions:[{DocumentVersionID:'95'+n, IsCurrentVersion:true, EncryptedDocumentVersionID:'VER'+n,
    DocumentFragments:[{EncryptedDocumentFragmentID:'HFRAG'+n}]}],
  ParentLinks:[{DocumentID:id, ParentID:'35737118', ParentTypeID:'1', NodeID:'101060002'},
               {DocumentID:id, ParentID:'1129878580', ParentTypeID:'3', NodeID:null}]});
const hearing={DocumentCount:HEARING_COUNT, Documents:[], Event:{TypeId:{Description:'Calendar Setting Conference'},
  Documents:[hdoc('49586045', 1), hdoc('49586047', 2)]}};
const fdoc={DocumentID:'7', DocumentName:'order.pdf', DocumentTypeID:{CodeID:'1', Description:'Public'},
  ParentLinks:[{ParentTypeID:'1', ParentID:'35737118', NodeID:'101060002'}]};
const fver={IsCurrentVersion:true, DocumentFragments:[{EncryptedDocumentFragmentID:'EFRAG'}]};
const filing={Event:{TypeId:{Description:'Order'}}};
const scopes={hearing:{event:hearing},
  filing:{event:filing, $eval:k=>({intent:1, doc:fdoc, version:fver, event:filing})[k]}};
window.angular={element:el=>({scope:()=>scopes[el.dataset && el.dataset.kind] || null})};
</script>"""


def test_hearing_documents_behind_the_selector_icon_are_each_discovered(portal):
    """Issue #61: event documents were found, hearing documents were not."""
    from src.features._docket_documents import _DOCUMENTS_JS
    portal._page.set_content(_HEARING_CASE.replace("HEARING_COUNT", "2"))
    events = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#case-events", "stamp": "t"})
    hearings = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#hearings", "stamp": "t"})
    assert len(events["documents"]) == 1 and events["advertised"] == 1
    docs = hearings["documents"]
    assert hearings["advertised"] == 2 and len(docs) == 2
    assert {d["section"] for d in docs} == {"#hearings"}
    assert [d["viewer"]["document_id"] for d in docs] == ["HFRAG1", "HFRAG2"]  # the current version, not DocumentVersion
    assert all(d["viewer"]["is_version_id"] is False and d["viewer"]["case_id"] == "35737118"
               and d["viewer"]["node_id"] == "101060002" and d["viewer"]["event_name"] == "Calendar Setting Conference"
               for d in docs)
    assert [(d["event_date"], d["event_type"], d["event_officer"]) for d in docs] == [
        ("01/07/2026", "Calendar Setting Conference (11:00 AM)", "CULLER, JENA P")] * 2
    assert len({_identity(d) for d in docs}) == 2 and all(_identity(d) for d in docs)
    uncertain = []
    found = list(_DocumentBrowser._documents(hearings, "#hearings", 1, uncertain, "https://x/Portal", "20CVD006144-590"))
    assert uncertain == [] and [d.section for d in found] == ["#hearings"] * 2
    assert all("documentID=HFRAG" in d.viewer_url for d in found)


def test_hearing_that_advertises_more_documents_than_it_holds_is_incomplete(portal):
    from src.features._docket_documents import _DOCUMENTS_JS
    portal._page.set_content(_HEARING_CASE.replace("HEARING_COUNT", "3"))
    hearings = portal._page.evaluate(_DOCUMENTS_JS, {"section": "#hearings", "stamp": "t"})
    uncertain = []
    assert len(list(_DocumentBrowser._documents(hearings, "#hearings", 1, uncertain))) == 2
    assert uncertain[0][2] == "advertised_document_control_missing"


def test_hearing_documents_are_saved_under_hearings_notices_and_orders(portal, server, tmp_path):
    from src.features._docket_files import _FilingBatch
    base, original, calls = server
    portal._ctx.add_cookies([{"name": "portal", "value": "authenticated", "url": base}])
    portal._page.goto(base + "/Portal/Home/WorkspaceMode")  # the viewer address is built from the page's origin
    portal._page.set_content(_HEARING_CASE.replace("HEARING_COUNT", "2"))
    batch = _FilingBatch(); batch.process(portal, "20CVD006144-590", tmp_path / "CaseFiles")
    result = batch.report()
    assert result.complete and result.saved == 3 and result.failed == 0
    assert len(list(tmp_path.glob("CaseFiles/**/Hearings/Notices & Orders/*.pdf"))) == 2
    assert len(list(tmp_path.glob("CaseFiles/**/Case Events/*.pdf"))) == 1
    assert sum("documentID=HFRAG" in c for c in calls) == 2

class _FakeResponse:
    def __init__(self, status, content_type, body=b"%PDF-1.4 x"):
        self.status, self.headers, self._body = status, {"content-type": content_type}, body

    def body(self):
        return self._body

    def dispose(self):
        pass


def _browser_with(portal, response):
    portal._ctx = type("Ctx", (), {"request": type("Req", (), {"get": lambda self, url, **kw: response})()})()
    return _DocumentBrowser(portal)


def test_direct_fetch_accepts_only_a_200_that_is_not_html(portal):
    assert _browser_with(portal, _FakeResponse(200, "application/pdf"))._fetch_direct("u", "f.pdf").data.startswith(b"%PDF")
    for response in (_FakeResponse(202, "text/html"), _FakeResponse(200, "text/html"), _FakeResponse(403, "application/pdf")):
        with pytest.raises(PortalError):
            _browser_with(portal, response)._fetch_direct("u", "f.pdf")


def test_direct_download_falls_back_to_the_click_and_stops_trying_after_three_misses(portal, monkeypatch):
    browser = _DocumentBrowser(portal)
    calls = []
    monkeypatch.setattr(browser, "_fetch_direct", lambda url, name: calls.append(url) or (_ for _ in ()).throw(PortalError("direct_http_202")))
    portal._page.set_content("<html></html>")
    doc = _PortalDocument("d1", "f.pdf", "tok", "", viewer_url="https://example.test/viewer")
    for _ in range(5):
        with pytest.raises(PortalError, match="document_handle_expired_rediscover_required"):
            browser.download(doc)  # the click path runs after each failed direct fetch
    assert len(calls) == 5  # three tries for the first document, one each for the next two, then no more direct fetches
    assert _DocumentBrowser(portal)._direct_misses == 3  # a new browser object sees the same count


def test_direct_viewer_fetch_end_to_end_uses_the_session_and_skips_the_click(portal, server):
    base, data, calls = server
    portal._ctx.add_cookies([{"name": "portal", "value": "authenticated", "url": base}])
    browser = _DocumentBrowser(portal)
    doc = _PortalDocument("d1", "f.pdf", "no-such-handle", "", viewer_url=base + "/Portal/DocumentViewer/DisplayDoc?documentID=ABC&caseNum=1")
    payload = browser.download(doc)  # no page handle exists, so this can only have come from the direct fetch
    _validate_document(payload)
    assert payload.data == data and payload.filename == "Direct.pdf"
    assert any(c.startswith("/Portal/DocumentViewer/DisplayDoc") for c in calls)


def test_bot_check_202_is_not_saved_as_a_document_and_falls_back(portal, server):
    base, data, calls = server
    portal._ctx.add_cookies([{"name": "portal", "value": "authenticated", "url": base}])
    browser = _DocumentBrowser(portal)
    doc = _PortalDocument("d1", "f.pdf", "no-such-handle", "", viewer_url=base + "/Portal/DocumentViewer/DisplayDoc?documentID=CHALLENGE")
    with pytest.raises(PortalError, match="document_handle_expired_rediscover_required"):
        browser.download(doc)  # the 202 page never became a saved file; the click path ran next
    assert browser._direct_misses == 1


def test_pager_midrender_with_new_index_but_old_rows_is_not_taken_as_the_next_page(portal):
    """Live 26CV026858-910: page 2 was marked selected while page 1's 50 rows were still on screen."""
    pages = [["a", "b"], ["c", "d"], ["e"]]
    move = ("{const t=current+1;setTimeout(()=>{for(const b of document.querySelectorAll('[data-n]')) b.classList.toggle('md-primary',Number(b.dataset.n)===t);"
            "document.querySelector('.roa-event-info-event').append(' (updating)')},20);setTimeout(()=>render(t),900)}")
    html = card(pages, 5).replace(
        "roaSection:{eventInfo:{Count:5}}",
        "roaSection:{get eventInfo(){return {Count:5,CurrentPage:current,Events:pages[current-1]}}}")
    html = html.replace("onclick=()=>setTimeout(()=>render(current+1),20)", "onclick=()=>" + move)
    portal._page.set_content(html)
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.filename for d in docs][:2] == ["a.pdf", "b.pdf"] and len(docs) == 5


def test_pager_waits_for_the_row_count_the_target_page_must_show(portal):
    """Live 26CV026858-910: after Next the screen and the portal's data both still held 50 rows for 'page 2',
    which must show 15 (total 65, 50 per page). The row count of the target page is the reliable test."""
    pages = [["a", "b"], ["c", "d"], ["e"]]
    move = ("{const t=current+1;setTimeout(()=>{current=t;for(const b of document.querySelectorAll('[data-n]')) b.classList.toggle('md-primary',Number(b.dataset.n)===t);"
            "document.querySelector('.roa-event-info-event').append(' (updating)')},20);setTimeout(()=>render(t),900)}")
    html = card(pages, 5).replace(
        "roaSection:{eventInfo:{Count:5}}",
        "roaSection:{get eventInfo(){return {Count:5,CurrentPage:current,Events:Array.from(document.querySelectorAll('.roa-event-info-event'))}}}")
    html = html.replace("onclick=()=>setTimeout(()=>render(current+1),20)", "onclick=()=>" + move)
    portal._page.set_content(html)
    docs = list(_DocumentBrowser(portal).iter_case("C1"))
    assert [d.filename for d in docs] == ["a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"]


def test_failed_filing_is_retried_once_in_the_same_run_and_the_case_completes(tmp_path):
    from src.features._docket_files import _FilingBatch
    doc = _PortalDocument("id-1", "f.pdf", "tok", title="2026-01-01 Order")
    calls = []

    class FlakyPortal:
        def iter_documents(self, case_number, on_progress=None, stop=None):
            yield doc

        def download_document(self, document, stop=None):
            calls.append(document.identity)
            if len(calls) == 1:
                raise PortalError("WAF challenge did not clear")  # the portal's bot check, once
            return _DocumentPayload(_simple_pdf(["filing"]), "f.pdf", "application/pdf")

    batch = _FilingBatch()
    batch.process(FlakyPortal(), "C1", tmp_path / "Case No. C1")
    report = batch.report()
    assert calls == ["id-1", "id-1"]
    assert (report.saved, report.failed) == (1, 0) and report.complete
    assert len(list(tmp_path.rglob("*.pdf"))) == 1


def test_filing_that_fails_twice_is_still_reported_failed_and_incomplete(tmp_path):
    from src.features._docket_files import _FilingBatch
    doc = _PortalDocument("id-1", "f.pdf", "tok", title="2026-01-01 Order")

    class DeadPortal:
        def iter_documents(self, case_number, on_progress=None, stop=None):
            yield doc

        def download_document(self, document, stop=None):
            raise PortalError("WAF challenge did not clear")

    batch = _FilingBatch()
    batch.process(DeadPortal(), "C1", tmp_path / "Case No. C1")
    report = batch.report()
    assert report.failed == 1 and not report.complete


def test_every_page_is_read_before_the_first_document_is_handed_over(portal):
    """Downloading page 1 takes minutes; the pager must already be done by then."""
    portal._page.set_content(material([["a", "b"], ["c", "d"], ["e"]]))
    docs = _DocumentBrowser(portal).iter_case("C1")
    first = next(docs)
    assert first.filename == "a.pdf"
    assert portal._page.evaluate("current") == 3  # the pager had already reached the last page
    assert [d.filename for d in docs] == ["b.pdf", "c.pdf", "d.pdf", "e.pdf"]


def test_direct_fetch_is_retried_before_the_click_is_used(portal, monkeypatch):
    browser = _DocumentBrowser(portal)
    attempts = []

    def flaky(url, name):
        attempts.append(url)
        if len(attempts) < 3:
            raise PortalError("direct_http_202")
        return _DocumentPayload(b"%PDF-1.4 x", name, "application/pdf")

    monkeypatch.setattr(browser, "_fetch_direct", flaky)
    payload = browser.download(_PortalDocument("d1", "f.pdf", "tok", "", viewer_url="https://example.test/v"))
    assert payload.data.startswith(b"%PDF") and len(attempts) == 3 and browser._direct_misses == 0


def test_blocked_direct_fetch_is_recovered_by_loading_the_address_in_a_tab(portal, server):
    base, data, calls = server
    portal._ctx.add_cookies([{"name": "portal", "value": "authenticated", "url": base}])
    browser = _DocumentBrowser(portal)
    doc = _PortalDocument("d1", "f.pdf", "no-such-handle", "", viewer_url=base + "/Portal/DocumentViewer/DisplayDoc?documentID=TABONLY")
    payload = browser.download(doc)  # plain requests get the 202 bot check; the tab clears it and downloads
    _validate_document(payload)
    assert payload.data == data and browser._direct_misses == 0
    again = browser.download(_PortalDocument("d2", "g.pdf", "no-such-handle", "", viewer_url=base + "/Portal/DocumentViewer/DisplayDoc?documentID=TABONLY"))
    assert again.data == data  # the cleared session now serves plain requests


def test_a_binary_attachment_that_mentions_html_is_not_mistaken_for_an_error_page():
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + b"Subject: Order <html><body>text</body></html>" + b"\x00" * 200
    _validate_document(_DocumentPayload(ole, "26CV000427-800.msg", "application/binary"))  # no exception
    for page in (b"<!DOCTYPE html><html><body>Please sign in</body></html>", b"  <html><head></head></html>"):
        with pytest.raises(PortalError, match="document_response_html"):
            _validate_document(_DocumentPayload(page, "x.pdf", "application/octet-stream"))
    with pytest.raises(PortalError, match="document_response_html"):
        _validate_document(_DocumentPayload(ole, "x.msg", "text/html"))  # a declared HTML type is still refused


class _PrefetchPortal:
    """A portal stand-in with the tab-free fetch: records how many fetches overlap."""

    def __init__(self, docs, fail=()):
        import threading
        self.docs, self.fail = docs, set(fail)
        self.lock, self.live, self.peak, self.fetched, self.serial = threading.Lock(), 0, 0, [], []

    def refresh_http(self):
        self.refreshed = getattr(self, "refreshed", 0) + 1

    def iter_documents(self, case_number, on_progress=None, stop=None):
        yield from self.docs

    def fetch_http(self, url, filename):
        import time
        with self.lock:
            self.live += 1
            self.peak = max(self.peak, self.live)
        try:
            time.sleep(0.15)
            if url in self.fail:
                raise PortalError("direct_http_202")
            self.fetched.append(url)
            return _DocumentPayload(_simple_pdf([url]), filename, "application/pdf")
        finally:
            with self.lock:
                self.live -= 1

    def download_document(self, document, stop=None):
        self.serial.append(document.identity)
        return _DocumentPayload(_simple_pdf([document.identity]), document.filename, "application/pdf")


def _docs(n):
    return [_PortalDocument(f"id-{i}", f"f{i}.pdf", f"t{i}", title=f"2026-01-{i + 1:02d} Order {i}",
                            viewer_url=f"https://example.test/v{i}") for i in range(n)]


@pytest.fixture(autouse=True)
def _no_prefetch_stagger(monkeypatch):
    """The live gap between request starts would only slow these tests down."""
    from src.features._docket_files import _FilingBatch
    monkeypatch.setattr(_FilingBatch, "PREFETCH_STAGGER_S", (0.0, 0.0))


def test_a_whole_case_is_in_flight_at_once(tmp_path):
    from src.features._docket_files import _FilingBatch
    portal = _PrefetchPortal(_docs(20))
    batch = _FilingBatch()
    batch.process(portal, "C1", tmp_path / "Case No. C1")
    assert batch.report().saved == 20 and portal.serial == []
    assert portal.peak > 3  # beyond the old three-at-a-time cap


def test_request_starts_are_spaced_by_the_stagger(tmp_path, monkeypatch):
    import time
    from src.features._docket_files import _FilingBatch
    monkeypatch.setattr(_FilingBatch, "PREFETCH_STAGGER_S", (0.05, 0.05))
    portal = _PrefetchPortal(_docs(4))
    starts = []
    fetch = portal.fetch_http
    portal.fetch_http = lambda url, filename: (starts.append(time.monotonic()), fetch(url, filename))[1]
    _FilingBatch().process(portal, "C1", tmp_path / "Case No. C1")
    starts.sort()
    assert len(starts) == 4 and all(b - a >= 0.04 for a, b in zip(starts, starts[1:]))


def test_cancel_during_the_stagger_stops_the_case(tmp_path, monkeypatch):
    from contracts import SearchAbortedError
    from src.features._docket_files import _FilingBatch
    monkeypatch.setattr(_FilingBatch, "PREFETCH_STAGGER_S", (5.0, 5.0))
    portal = _PrefetchPortal(_docs(3))
    calls = {"n": 0}
    def stop():
        calls["n"] += 1
        return calls["n"] > 3
    with pytest.raises(SearchAbortedError):
        _FilingBatch().process(portal, "C1", tmp_path / "Case No. C1", stop=stop)


def test_downloads_overlap_and_every_document_is_saved_once(tmp_path):
    from src.features._docket_files import _FilingBatch
    portal = _PrefetchPortal(_docs(9))
    batch = _FilingBatch()
    batch.process(portal, "C1", tmp_path / "Case No. C1")
    report = batch.report()
    assert report.saved == 9 and report.failed == 0 and report.complete
    assert portal.peak >= 2 and portal.peak <= _FilingBatch.PREFETCH_WORKERS  # overlapped, and bounded
    assert len(list(tmp_path.rglob("*.pdf"))) == 9 and portal.serial == []


def test_a_failed_prefetch_falls_back_to_the_serial_download(tmp_path):
    from src.features._docket_files import _FilingBatch
    portal = _PrefetchPortal(_docs(4), fail={"https://example.test/v2"})
    batch = _FilingBatch()
    batch.process(portal, "C1", tmp_path / "Case No. C1")
    report = batch.report()
    assert report.saved == 4 and report.failed == 0 and portal.serial == ["id-2"]


def test_documents_already_saved_are_not_fetched_again(tmp_path):
    from src.features._docket_files import _FilingBatch
    first = _PrefetchPortal(_docs(3)); _FilingBatch().process(first, "C1", tmp_path / "Case No. C1")
    again = _PrefetchPortal(_docs(3)); batch = _FilingBatch(); batch.process(again, "C1", tmp_path / "Case No. C1")
    assert again.fetched == [] and again.serial == [] and batch.report().already_present == 3


def test_the_http_session_is_refreshed_after_a_blocked_fetch_is_recovered(tmp_path):
    from src.features._docket_files import _FilingBatch
    portal = _PrefetchPortal(_docs(4), fail={"https://example.test/v1"})
    _FilingBatch().process(portal, "C1", tmp_path / "Case No. C1")
    assert portal.refreshed == 2  # once at the start of the case, once after the recovery
