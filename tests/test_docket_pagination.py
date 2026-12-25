"""Local synthetic DOM tests: real JavaScript/selectors, no court/network access."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import TimeoutError as PWTimeout, sync_playwright

from contracts import SearchAbortedError
from src.features.docket import _PlaywrightPortal
from src.features._docket_pagination import _ResultCollector, _ScopedPager, _NAV_JS
from src.features import _docket_pagination as pagination_module


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chrome = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
        executable = str(chrome) if chrome.exists() else pw.chromium.executable_path
        if not Path(executable).exists():
            pytest.skip("local DOM tests require Chrome or Playwright Chromium")
        browser = pw.chromium.launch(executable_path=executable, headless=True,
                                     args=["--disable-background-networking"])
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    page.route("**/*", lambda route: route.abort())
    yield page
    page.close()


_HTML = r"""<div id="Grid"></div><script>
const config = CONFIG;
window.trace = [];
let outerIndex = 0;
function pager(owner, index, size, total, move) {
    const el = document.createElement('div'); el.className = 'k-pager-wrap';
    el.innerHTML = `<ul class="k-pager-numbers"><li><span class="k-state-selected" data-page="${index+1}">${index+1}</span></li></ul>
        <select class="unused"></select><span class="k-pager-sizes"><select><option>${size}</option></select></span>
        <span class="k-pager-info">${total ? index*size+1 : 0} - ${Math.min((index+1)*size,total)} of ${total} items</span>
        <a title="Go to the next page" class="${(index+1)*size >= total ? 'k-state-disabled' : ''}">Next</a>`;
    el.querySelector('a').onclick = () => {
        trace.push([owner, index+2]);
        if (config.stall === owner) return;
        if (config.pagerOnly === owner) {
            el.querySelector('[data-page]').setAttribute('data-page', index+2); return;
        }
        setTimeout(() => move(index+1), config.delay || 0);
    };
    return el;
}
function grid(card, item, index=0) {
    const old = card.querySelector('[id^="CaseResultsGrid_"]'); if (old) old.remove();
    const el = document.createElement('div'); el.id = 'CaseResultsGrid_' + item.id;
    const table = document.createElement('table'); const tbody = document.createElement('tbody');
    table.append(tbody); el.append(table);
    for (const entry of (item.pages[index] || [])) {
        const n = typeof entry === 'string' ? entry : entry.n;
        const url = typeof entry === 'string' ? '/app/RegisterOfActions/?id='+n : entry.url;
        const tr = document.createElement('tr');
        tr.innerHTML = `<td><a class="caseLink" data-url="${url}">${n}</a></td>`;
        tbody.append(tr);
    }
    const total = item.total ?? item.pages.flat().length;
    el.append(pager(el.id, index, item.size || item.pages[0].length || 1, total, i => grid(card,item,i)));
    card.append(el);
}
function render(index) {
    outerIndex = index;
    const root = document.getElementById('Grid'); root.replaceChildren();
    for (const item of config.pages[index]) {
        const card = document.createElement('div'); card.id='grid_'+item.id; card.className='party-card';
        const label=document.createElement('div'); label.className='party-card-row'; label.dataset.ctype='case';
        label.dataset.count=item.total ?? item.pages.flat().length;
        label.onclick=()=>setTimeout(()=>grid(card,item), config.delay || 0);
        card.append(label); root.append(card);
        if (!item.lazy) grid(card,item);
    }
    root.append(pager('Grid',index,config.size || config.pages[0].length || 1,
        config.total ?? config.pages.flat().length,render));
}
render(0);
</script>"""


def load(page, pages, **options):
    page.set_content(_HTML.replace("CONFIG", json.dumps(dict(pages=pages, **options))))


def party(id, *pages, **options):
    return dict(id=id, pages=list(pages), **options)


def collect(page, *, checkpoint=lambda: None):
    return _ResultCollector(page, "https://portal.example", checkpoint, lambda: None,
                            lambda count: None, PWTimeout, timeout_ms=350).collect()


def test_shared_portal_collector_traverses_15_parties_on_10_plus_5_pages(page):
    parties = [party(str(i), [f"CASE{i}"]) for i in range(15)]
    load(page, [parties[:10], parties[10:]])
    portal = _PlaywrightPortal("unused", delay_range=(0, 0))
    portal._page = page
    portal._timeout_error = PWTimeout
    result = portal._collect_all_rows(page)
    assert len(result.rows) == 15
    assert len(result.case_numbers) == 15
    assert result.issue is None
    assert page.evaluate("trace") == [["Grid", 2]]


def test_portal_stale_widget_total_does_not_confuse_party_count_with_unique_cases(page):
    parties = [party(str(i), [f"CASE{i % 6}"]) for i in range(15)]
    load(page, [parties[:10], parties[10:]])
    page.evaluate("""() => {
        const root=document.getElementById('Grid');
        root._data={kendoListView:{dataSource:{page:()=>outerIndex+1,pageSize:()=>10,total:()=>1}}};
        window.jQuery=el=>({data:key=>key ? (el._data||{})[key] : (el._data||{})});
    }""")
    result = collect(page)
    assert result.issue is None and len(result.rows) == 6
    assert page.evaluate("trace") == [["Grid",2]]


def test_widget_without_page_size_does_not_fail_a_single_party(page):
    # Live: one attorney card whose list widget answers pageSize() with nothing,
    # so Number(undefined) gave a NaN size and a row_count_mismatch on 1 vs nan.
    load(page, [[party("a", [f"CASE{i}" for i in range(6)])]])
    page.evaluate("""() => {
        const root=document.getElementById('Grid');
        root._data={kendoListView:{dataSource:{page:()=>1,pageSize:()=>undefined,total:()=>1}}};
        window.jQuery=el=>({data:key=>key ? (el._data||{})[key] : (el._data||{})});
    }""")
    result = collect(page)
    assert result.issue is None
    assert len(result.rows) == 6


def test_single_party_needs_no_page_size_when_its_pager_has_no_info_or_sizes(page):
    # Live run 2 also had pager_total=None: the outer pager showed no range text.
    load(page, [[party("a", [f"CASE{i}" for i in range(6)])]])
    page.evaluate("""() => {
        const outer=document.querySelector('#Grid > .k-pager-wrap');
        outer.querySelectorAll('.k-pager-info, .k-pager-sizes').forEach(el => el.remove());
        const root=document.getElementById('Grid');
        root._data={kendoListView:{dataSource:{page:()=>1,pageSize:()=>undefined,total:()=>1}}};
        window.jQuery=el=>({data:key=>key ? (el._data||{})[key] : (el._data||{})});
    }""")
    result = collect(page)
    assert result.issue is None
    assert len(result.rows) == 6


def test_count_diagnostics_are_scoped_raw_party_listings_and_unique_cases(page):
    load(page, [[party(str(i), [f"CASE{i % 6}"]) for i in range(10)]], total=15, size=12)
    page.evaluate("""() => {
        const root=document.getElementById('Grid');
        root._data={kendoListView:{dataSource:{page:()=>1,pageSize:()=>12,total:()=>1}}};
        window.jQuery=el=>({data:key=>key ? (el._data||{})[key] : (el._data||{})});
    }""")
    result = collect(page)
    diagnostic = result.issue.exception().diagnostics
    assert result.issue.reason == "row_count_mismatch"
    assert diagnostic.listing_kind == "parties"
    assert (diagnostic.expected, diagnostic.actual, diagnostic.unique_cases, diagnostic.total) == (12,10,6,15)
    assert (diagnostic.page_index, diagnostic.page_size, diagnostic.pager_total, diagnostic.widget_total) == (1,12,15,1)
    assert result.case_numbers == tuple(f"CASE{i}" for i in range(6))


def test_inner_pages_are_exhausted_on_each_outer_page_and_urls_retained(page):
    load(page, [[party("a", ["A", "B"], ["C"])], [party("b", ["D"], ["E"])]])
    result = collect(page)
    assert result.case_numbers == ("A", "B", "C", "D", "E")
    assert result.issue is None
    assert all(row.data_url.startswith("https://portal.example/app/") for row in result.rows)
    assert page.evaluate("trace") == [["CaseResultsGrid_a", 2], ["Grid", 2], ["CaseResultsGrid_b", 2]]


def test_duplicates_including_identical_inner_pages_do_not_stall(page):
    load(page, [[party("a", ["A", "B"], ["A", "B"])], [party("b", ["B", "C"])]])
    result = collect(page)
    assert result.issue is None
    assert result.case_numbers == ("A", "B", "C")


def test_identical_outer_party_pages_are_valid_after_targeted_render(page):
    load(page, [[party("a", ["A"])], [party("a", ["A"])]])
    result = collect(page)
    assert result.case_numbers == ("A",) and result.issue is None
    assert page.evaluate("trace") == [["Grid", 2]]


def test_duplicate_with_later_url_repairs_missing_detail_link(page):
    load(page, [[party("a", [{"n": " A ", "url": ""}]), party("b", ["A"])]])
    result = collect(page)
    assert result.case_numbers == ("A",)
    assert result.rows[0].data_url.endswith("id=A")


@pytest.mark.parametrize("knob", ["stall", "pagerOnly"])
@pytest.mark.parametrize("owner", ["Grid", "CaseResultsGrid_a"])
def test_timeout_or_pager_label_change_is_incomplete_and_keeps_rows(page, knob, owner):
    load(page, [[party("a", ["A"], ["B"])], [party("b", ["C"])]], **{knob: owner})
    result = collect(page)
    assert result.issue is not None
    assert result.issue.scope == owner and result.issue.page == 2
    assert result.issue.reason == "navigation_timeout"
    assert "A" in result.case_numbers
    if owner != "Grid":
        assert "C" in result.case_numbers  # independent parties can still be collected


def test_actual_page_size_and_lazy_or_zero_case_parties(page):
    load(page, [[party("a", ["A", "B", "C"], ["D"], lazy=True),
                 party("empty", [], total=0), party("c", ["E"])],
                [party("d", ["F"])]], size=3, delay=10)
    result = collect(page)
    assert result.issue is None
    assert result.case_numbers == ("A", "B", "C", "D", "E", "F")


def test_missing_grid_or_inconsistent_count_is_incomplete(page):
    load(page, [[party("a", ["A"], total=2), party("b", ["B"])]])
    result = collect(page)
    assert result.issue is not None
    assert result.case_numbers == ("A", "B")


def test_single_results_grid_uses_the_same_scoped_pagination(page):
    load(page, [[party("a", ["A", "B"], ["A", "C"])]])
    page.evaluate("""() => {
        const root=document.getElementById('Grid'); root.id='unused';
        const grid=root.querySelector('[id^="CaseResultsGrid_"]');
        grid.id='Grid'; grid.className='k-grid';
        // Preserve the synthetic grid renderer's ID on subsequent pages.
        const oldGrid=window.grid;
        window.grid=(card,item,index)=>{
            document.getElementById('Grid').remove(); oldGrid(card,item,index);
            card.querySelector('[id^="CaseResultsGrid_"]').id='Grid';
        };
    }""")
    result = collect(page)
    assert result.case_numbers == ("A", "B", "C")
    assert result.issue is None


def test_outer_sibling_pager_requires_matching_widget_datasource(page):
    load(page, [[party("a", ["A"])], [party("b", ["B"])]])
    page.evaluate("""() => {
        const root=document.getElementById('Grid');
        const handlers=[];
        const ds={page:()=>outerIndex+1,pageSize:()=>1,total:()=>2};
        const widget={dataSource:ds,bind:(_,fn)=>handlers.push(fn),unbind:(_,fn)=>handlers.splice(handlers.indexOf(fn),1)};
        root._data={kendoListView:widget};
        window.jQuery=el=>({data: key => key ? (el._data || {})[key] : (el._data || {})});
        function movePager() {
            const old=document.getElementById('outerPager'); if(old) old.remove();
            const p=root.lastElementChild; p.id='outerPager'; p._data={kendoPager:{dataSource:ds}};
            p.querySelector('a').onclick=()=>{trace.push(['Grid',outerIndex+2]);render(outerIndex+1);};
            document.body.append(p);
        }
        const original=render;
        render=index=>{original(index);movePager();handlers.slice().forEach(fn=>fn());};
        movePager();
    }""")
    result = collect(page)
    assert result.case_numbers == ("A", "B") and result.issue is None
    assert page.evaluate("trace") == [["Grid", 2]]


def test_missing_outer_pager_cannot_borrow_inner_pager_or_claim_complete(page):
    load(page, [[party("a", ["A"], ["B"])], [party("b", ["C"])]])
    page.evaluate("document.getElementById('Grid').lastElementChild.remove()")
    result = collect(page)
    assert result.case_numbers == ("A", "B")
    assert result.issue.scope == "Grid"
    assert page.evaluate("trace") == [["CaseResultsGrid_a", 2]]


def test_missing_next_is_incomplete(page):
    load(page, [[party("a", ["A"])], [party("b", ["B"])]])
    page.evaluate("document.querySelector('#Grid > .k-pager-wrap a').remove()")
    result = collect(page)
    assert result.case_numbers == ("A",)
    assert result.issue.reason == "missing_next"


def test_page_size_can_come_from_scoped_range_when_size_select_is_absent(page):
    load(page, [[party("a", ["A"]), party("b", ["B"])], [party("c", ["C"])]])
    page.evaluate("document.querySelector('#Grid > .k-pager-wrap .k-pager-sizes').remove()")
    result = collect(page)
    assert result.case_numbers == ("A", "B", "C") and result.issue is None


def test_fresh_render_without_requested_page_index_is_a_stall(page):
    load(page, [[party("a", ["A"])], [party("b", ["B"])]])
    page.evaluate("""() => {
        document.querySelector('#Grid > .k-pager-wrap a').onclick=()=>render(0);
    }""")
    result = collect(page)
    assert result.case_numbers == ("A",)
    assert result.issue.reason == "navigation_timeout"


def test_required_cases_grid_that_never_loads_is_incomplete(page):
    load(page, [[party("a", ["A"], lazy=True), party("b", ["B"])]])
    page.evaluate("document.querySelector('#grid_a .party-card-row').onclick=()=>{}")
    result = collect(page)
    assert result.case_numbers == ("B",)
    assert result.issue.scope == "grid_a" and result.issue.reason == "case_grid_timeout"


def test_navigation_transport_error_keeps_discovered_subset(page):
    load(page, [[party("a", ["A"])], [party("b", ["B"])]])

    class FailingNavigation:
        def evaluate(self, expression, arg=None):
            if expression == _NAV_JS:
                raise RuntimeError("navigation transport failed")
            return page.evaluate(expression, arg)

        def wait_for_function(self, *args, **kwargs):
            return page.wait_for_function(*args, **kwargs)

    result = collect(FailingNavigation())
    assert result.case_numbers == ("A",)
    assert result.issue.scope == "Grid" and result.issue.page == 2
    assert result.issue.reason == "navigation_error"


def test_cancellation_during_navigation_propagates_without_partial_salvage(page):
    load(page, [[party("a", ["A"])], [party("b", ["B"])]], stall="Grid")

    def stop_after_navigation():
        if page.evaluate("trace.length"):
            raise SearchAbortedError()

    with pytest.raises(SearchAbortedError):
        collect(page, checkpoint=stop_after_navigation)
    assert page.evaluate("Object.keys(window.__proSePagerWatches || {})") == []


def test_shared_collector_preserves_human_captcha_hook_and_progress(page):
    load(page, [[party("a", ["A"])], [party("b", ["B"])]])
    page.evaluate("""() => {
        const button=document.querySelector('#Grid > .k-pager-wrap a');
        const click=button.onclick;
        button.onclick=()=>{document.title='Human Verification';click();};
    }""")
    portal = _PlaywrightPortal("unused", delay_range=(0, 0))
    portal._page = page
    portal._timeout_error = PWTimeout
    asked = []
    ticks = []

    def human_hook():
        asked.append(True)
        page.evaluate("document.title='Smart Search'")

    portal._on_captcha = human_hook
    result = portal._collect_all_rows(page, on_progress=ticks.append)
    assert result.case_numbers == ("A", "B") and result.issue is None
    assert asked == [True]
    assert ticks and {p.phase for p in ticks} == {"search"}
    assert ticks[-1].done == 2


def test_human_captcha_wait_does_not_spend_navigation_timeout(monkeypatch):
    clock = [0.0]
    polls = []
    monkeypatch.setattr(pagination_module.time, "monotonic", lambda: clock[0])

    def human_gate():
        clock[0] += 60  # Simulate a minute spent with the existing human hook.

    class RenderPage:
        def wait_for_function(self, expression, *, arg, timeout):
            polls.append(timeout)
            if len(polls) == 1:
                clock[0] += timeout / 1000
                raise TimeoutError()

    pager = _ScopedPager(RenderPage(), {"id": "Grid", "kind": "parties"},
                         human_gate, lambda: None, TimeoutError, timeout_ms=1000)
    pager.wait("render-ready", {})
    assert len(polls) == 2


def test_render_wait_timeout_raises_playwrights_own_timeout_error():
    # Live: Playwright's TimeoutError needs a message; a bare call raised
    # TypeError and dropped the whole case's document discovery.
    from playwright.sync_api import TimeoutError as PWTimeout

    class NeverReady:
        def wait_for_function(self, expression, *, arg, timeout):
            raise PWTimeout("not yet")

    pager = _ScopedPager(NeverReady(), {"id": "case-events", "kind": "documents"},
                         lambda: None, lambda: None, PWTimeout, timeout_ms=0)
    with pytest.raises(PWTimeout, match="render_wait_timeout:case-events"):
        pager.wait("render-ready", {})
