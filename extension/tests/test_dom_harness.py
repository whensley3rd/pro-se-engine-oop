"""Runs the extension's JavaScript against the Python engine's synthetic portal markup
(tests/test_docket_pagination.py, tests/test_docket_documents.py, tests/fixtures) and compares
the results with the Python engine's own on the same markup. No court network traffic.

Run from the Python repository's root (the extension's tests need its `tests` and `src`
packages):  python -m pytest <path to>/extension/tests/test_dom_harness.py
"""

from __future__ import annotations

import json
import mimetypes
from pathlib import Path

import pytest
from playwright.sync_api import TimeoutError as PWTimeout

from src.features._docket_documents import _DocumentBrowser
from src.features._docket_pagination import _ResultCollector
from src.features.docket import _PlaywrightPortal
from tests.test_docket_documents import _PAGED, material
from tests.test_docket_pagination import _HTML, browser  # noqa: F401  (browser is a fixture)

EXT = Path(__file__).resolve().parents[1]
FIXTURES = Path.cwd() / "tests" / "fixtures"
ORIGIN = "https://ext.test"
PAGE = ('<!doctype html><html><body>BODY<script src="/portal-dom.js"></script>'
        '<script type="module" src="/tests/harness_page.js"></script></body></html>')


def _serve(context, body: str):
    def handle(route):
        url = route.request.url
        path = url.removeprefix(ORIGIN).split("?")[0]
        if url.startswith(ORIGIN) and path in ("/", "/index.html"):
            route.fulfill(status=200, content_type="text/html", body=PAGE.replace("BODY", body))
            return
        file = EXT / path.lstrip("/")
        if url.startswith(ORIGIN) and file.is_file():
            route.fulfill(status=200, content_type=mimetypes.guess_type(file.name)[0] or "text/plain",
                          body=file.read_bytes())
            return
        route.abort()
    context.route("**/*", handle)


@pytest.fixture
def context(browser):  # noqa: F811
    ctx = browser.new_context()
    yield ctx
    ctx.close()


@pytest.fixture
def js(context):
    """Loads body into the extension harness page and returns the page."""
    def load(body: str):
        page = context.new_page()
        _serve(context, body)
        page.goto(f"{ORIGIN}/index.html")
        page.wait_for_function("window.harnessReady === true", timeout=10_000)
        return page
    return load


@pytest.fixture
def py_page(browser):  # noqa: F811
    page = browser.new_page()
    page.route("**/*", lambda route: route.abort())
    yield page
    page.close()


def _outer(parties, **options):
    return _HTML.replace("CONFIG", json.dumps(dict(pages=parties, **options)))


def party(id, *pages, **options):
    return dict(id=id, pages=list(pages), **options)


def _python_collect(page, body):
    page.set_content(body)
    result = _ResultCollector(page, "https://portal-nc.tylertech.cloud", lambda: None, lambda: None,
                              lambda count: None, PWTimeout, timeout_ms=350).collect()
    return list(result.case_numbers), (result.issue.reason if result.issue else None)


def _both_collect(js, py_page, body):
    expected = _python_collect(py_page, body)
    got = js(body).evaluate("() => window.harness.collect(350)")
    return expected, (got["numbers"], got["issue"]["reason"] if got["issue"] else None), got


SCENARIOS = {
    "fifteen_parties_ten_plus_five": lambda: _outer(
        [[party(str(i), [f"CASE{i}"]) for i in range(10)], [party(str(i), [f"CASE{i}"]) for i in range(10, 15)]]),
    "inner_pages_on_each_outer_page": lambda: _outer(
        [[party("a", ["A", "B"], ["C"])], [party("b", ["D"], ["E"])]]),
    "duplicates_across_pages": lambda: _outer(
        [[party("a", ["A", "B"], ["A", "B"])], [party("b", ["B", "C"])]]),
    "identical_outer_pages": lambda: _outer([[party("a", ["A"])], [party("a", ["A"])]]),
    "lazy_cards": lambda: _outer([[party("a", ["A", "B"], lazy=True), party("b", ["C"], lazy=True)]]),
    "outer_stalls": lambda: _outer([[party("a", ["A"])], [party("b", ["B"])]], stall="Grid"),
    "inner_stalls": lambda: _outer([[party("a", ["A"], ["B"])]], stall="CaseResultsGrid_a"),
    "outer_pager_label_moves_without_render": lambda: _outer(
        [[party("a", ["A"])], [party("b", ["B"])]], pagerOnly="Grid"),
    "short_outer_page": lambda: _outer([[party(str(i), [f"CASE{i}"]) for i in range(10)]], total=15, size=12),
    "inner_total_disagrees": lambda: _outer([[party("a", ["A", "B"], total=3)]]),
}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_collector_agrees_with_the_python_collector(js, py_page, name):
    python, extension, got = _both_collect(js, py_page, SCENARIOS[name]())
    assert extension == python, got


def test_fifteen_parties_are_read_and_the_pager_turns_once(js):
    page = js(SCENARIOS["fifteen_parties_ten_plus_five"]())
    got = page.evaluate("() => window.harness.collect(350)")
    assert got["issue"] is None and len(got["numbers"]) == 15
    assert page.evaluate("window.harness.trace()") == [["Grid", 2]]
    assert all(u.startswith("https://portal-nc.tylertech.cloud/app/") for u in got["urls"])


# ---- documents ---------------------------------------------------------------------


@pytest.fixture
def py_portal(browser):  # noqa: F811
    context = browser.new_context()
    page = context.new_page()
    portal = _PlaywrightPortal("unused", delay_range=(0, 0))
    portal._page, portal._ctx, portal._timeout_error = page, context, PWTimeout
    portal._open_case = lambda number: None
    yield portal
    context.close()


def _keys(d):
    return dict(identity=d["identity"], filename=d["filename"], title=d["title"], section=d["section"],
                event_date=d["event_date"], event_index=d["event_index"], unavailable=d["unavailable"])


def _python_docs(portal, body):
    portal._page.set_content(body)
    docs, error = [], None
    try:
        for d in _DocumentBrowser(portal).iter_case("C1"):
            docs.append(d)
    except Exception as exc:  # IncompleteCollectionError carries scope/reason
        error = {"name": type(exc).__name__, "reason": getattr(exc, "reason", None), "scope": getattr(exc, "scope", None)}
    return [_keys(vars(d)) for d in docs], error


def _js_docs(js, body):
    got = js(body).evaluate("() => window.harness.docs()")
    return [_keys(d) for d in got["docs"]], got["error"]


def _read(name, **replace):
    text = (FIXTURES / name).read_text(encoding="utf-8")
    for old, new in replace.items():
        text = text.replace(old, new)
    return text


DOC_BODIES = {
    "lazy_expand_and_kendo_pages": _PAGED,
    "material_pager_three_pages": material([["a", "b"], ["c", "d"], ["e"]]),
    "material_pager_that_never_moves": material([["a", "b"], ["c"]], move="0"),
    "event_rows_fixture": _read("roa_event_rows.html"),
    "live_layout_fixture": _read("roa_live_layout.html"),
    "consent_order_fixture": _read("consent_order_document.html", DOCUMENT_URL="/document/x"),
}


@pytest.mark.parametrize("name", sorted(DOC_BODIES))
def test_document_discovery_agrees_with_the_python_reader(js, py_portal, name):
    body = DOC_BODIES[name]
    python = _python_docs(py_portal, body)
    extension = _js_docs(js, body)
    assert extension[0] == python[0], name
    assert (extension[1] or {}).get("reason") == (python[1] or {}).get("reason"), (name, extension[1], python[1])
    assert (extension[1] or {}).get("scope") == (python[1] or {}).get("scope"), (name, extension[1], python[1])


def test_material_pager_finds_every_filing_in_order(js):
    got = js(DOC_BODIES["material_pager_three_pages"]).evaluate("() => window.harness.docs()")
    assert got["error"] is None
    assert [d["filename"] for d in got["docs"]] == ["a.pdf", "b.pdf", "c.pdf", "d.pdf", "e.pdf"]


def test_event_rows_give_date_type_and_description(js):
    got = js(DOC_BODIES["event_rows_fixture"]).evaluate("() => window.harness.snapshot('#case-events')")
    assert [(d["event_date"], d["event_type"], d["event_description"]) for d in got["documents"]] == [
        ("10/10/2025", "Amended Pleading", "Motion to Show Cause"),
        ("10/10/2025", "Motion to Show Cause", ""),
        ("09/08/2025", "Motion for Change of Venue", "Randolph County, North Carolina"),
        ("04/22/2025", "Injunction", ""),
    ]


@pytest.mark.parametrize("name", ["event_rows_fixture", "live_layout_fixture"])
def test_event_parsing_agrees_with_the_python_parser(js, py_portal, name):
    body = DOC_BODIES[name]
    py_portal._page.set_content(body)
    expected = [dict(index=e.index, event_date=e.event_date.isoformat() if e.event_date else "", description=e.description,
                     filing_party=e.filing_party, judicial_officer=e.judicial_officer, created_text=e.created_text)
                for e in py_portal._parse_events(py_portal._page)]
    got = js(body).evaluate("() => window.harness.events()")
    assert got == expected
