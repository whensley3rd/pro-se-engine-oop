"""Loads the unpacked extension into Playwright's bundled Chromium (branded Chrome 137+ ignores
--load-extension) and exercises the Chrome-API glue in lib/portal.js against a stand-in for the
portal host: script injection into the page's MAIN world, navigation, CAPTCHA gating,
authenticated fetch, trusted click and popup tracking, debugger PDF printing, the runner page and
its IndexedDB. No traffic leaves the machine: every request to the portal host is answered here.

Run:  python -m pytest <path to>/extension/tests/test_extension_smoke.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

EXT = Path(__file__).resolve().parents[1]
HOST = "https://portal-nc.tylertech.cloud"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"

PAGES = {
    "/Portal/Home/Dashboard/29": "<html><title>Smart Search</title><body><p id=a>search</p></body></html>",
    "/Portal/case/ok": (
        "<html><title>Register of Actions</title><body>"
        "<span class='roa-label'>Case Type:</span><span class='roa-value'>Civil</span>"
        "<div class='roa-event-info-event'><div>01/02/2026</div><div>Order</div><div>Index # 7</div></div></body></html>"),
    "/Portal/case/popup": (
        "<html><title>Popup</title><body><button id='go' style='position:absolute;left:20px;top:20px;width:80px;height:30px' "
        "onclick=\"window.open('/Portal/case/ok')\">open</button></body></html>"),
    "/Portal/case/bare": (
        "<html><title>Case</title><body><button id='go' style='position:absolute;left:20px;top:20px;width:80px;height:30px' "
        "onclick=\"window.open('/Portal/DocumentViewer/Inline?documentID=B')\">doc</button></body></html>"),
    "/Portal/case/settled": (
        "<html><title>Register of Actions</title><body><span class='roa-label'>Case Type:</span>"
        "<span class='roa-value'>Civil</span><h3>Financial Information</h3></body></html>"),
    "/Portal/case/captcha": "<html><title>Human Verification</title><body><div id='captcha-container'>solve</div></body></html>",
}


def _handle(route):
    path = route.request.url.removeprefix(HOST).split("?")[0]
    if path.startswith("/Portal/DocumentViewer/Inline"):
        route.fulfill(status=200, body=PDF, headers={"content-type": "application/pdf", "content-length": str(len(PDF))})
    elif path.startswith("/Portal/DocumentViewer/DisplayDoc"):
        route.fulfill(status=200, body=PDF, headers={
            "content-type": "application/pdf", "content-disposition": 'attachment; filename="Direct.pdf"',
            "content-length": str(len(PDF))})
    elif path in PAGES:
        route.fulfill(status=200, content_type="text/html", body=PAGES[path])
    else:
        route.fulfill(status=404, body="no")


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    with sync_playwright() as pw:
        exe = pw.chromium.executable_path
        if not Path(exe).exists():
            pytest.skip("needs Playwright's Chromium")
        context = pw.chromium.launch_persistent_context(
            str(tmp_path_factory.mktemp("profile")), executable_path=exe, headless=True,
            args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}"])
        context.route(f"{HOST}/**", _handle)
        yield context
        context.close()


@pytest.fixture(scope="module")
def runner(ctx):
    worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15_000)
    ext_id = worker.url.split("/")[2]
    page = ctx.new_page()
    page.goto(f"chrome-extension://{ext_id}/runner.html")
    page.wait_for_function("document.getElementById('searches') !== null")
    return page


def _hook(page, name: str):
    return page.evaluate("async ([name, host]) => (await import('./tests/smoke_page.js'))[name](host)", [name, HOST])


def test_service_worker_and_runner_page_load(ctx, runner):
    assert runner.evaluate("document.title") == "ProSe Docket"
    assert runner.evaluate("!!document.getElementById('form')")


def test_search_is_saved_to_indexeddb_and_listed(runner):
    runner.fill("#label", "Smoke search")
    runner.select_option("#mode", "case_number")
    runner.fill("#case_number", "21CVS000001-910")
    runner.click("#save")
    runner.wait_for_selector(".search strong")
    assert runner.inner_text(".search strong") == "Smoke search"
    runner.reload()
    runner.wait_for_selector(".search strong")  # survives a reload: it is in IndexedDB


def test_injects_into_the_main_world_navigates_and_reads_the_case_page(ctx, runner):
    tab = ctx.new_page()
    tab.goto(f"{HOST}/Portal/Home/Dashboard/29")
    out = _hook(runner, "readCase")
    assert out["labels"] == {"Case Type:": "Civil"}
    assert out["captcha"] is False
    assert out["events"] == ["01/02/2026" + chr(10) + "Order" + chr(10) + "Index # 7"]
    assert out["url"].endswith("/Portal/case/ok")


def test_authenticated_fetch_returns_the_bytes_and_headers(ctx, runner):
    out = _hook(runner, "fetchDoc")
    assert out["status"] == 200 and out["type"] == "application/pdf"
    assert 'filename="Direct.pdf"' in out["disposition"]
    assert out["length"] == len(PDF) and bytes(out["head"]) == b"%PDF-"


def test_debugger_prints_the_page_to_pdf(ctx, runner):
    out = _hook(runner, "printPdf")
    assert bytes(out["head"]) == b"%PDF-" and out["length"] > 500


def test_trusted_click_opens_a_popup_that_is_tracked_and_closed(ctx, runner):
    out = _hook(runner, "popupClick")
    assert out["opened"] is True


def test_a_captcha_page_pauses_and_resumes_when_it_clears(ctx, runner):
    runner.evaluate("async (host) => (await import('./tests/smoke_page.js')).startCaptchaJob(host)", HOST)
    for _ in range(60):  # paused and told the UI (extension pages forbid eval, so poll with evaluate)
        if "captcha" in runner.evaluate("() => window.events"):
            break
        runner.wait_for_timeout(250)
    assert "captcha" in runner.evaluate("() => window.events")
    assert runner.evaluate("Promise.race([window.__captchaJob, new Promise(r => setTimeout(() => r('waiting'), 300))])") == "waiting"
    # the human solves it: the page becomes a normal one
    page = [p for p in ctx.pages if p.url.startswith(HOST) and "captcha" in p.url][0]
    page.evaluate("document.title = 'Register of Actions'; document.getElementById('captcha-container').remove()")
    assert runner.evaluate("window.__captchaJob") == "done"
    assert "captcha-cleared" in runner.evaluate("window.events")


def test_click_path_takes_a_bare_pdf_popup_without_scripting_it(ctx, runner):
    out = _hook(runner, "clickBarePdf")
    assert bytes(out["head"]) == b"%PDF-" and out["length"] == len(PDF)
    assert out["back"].endswith("/Portal/case/bare")  # the case tab is back where it was
    assert out["popups"] == 1  # the popup was closed


def test_a_settled_case_page_is_reused_and_a_different_page_is_reloaded(ctx, runner):
    out = _hook(runner, "reuseCase")
    assert out["afterReuse"] == out["afterFirst"]  # no second navigation
    assert out["afterReload"] == out["afterReuse"] + 1
    assert out["url"].endswith("/Portal/case/settled")


def test_three_windows_read_cases_in_parallel_and_the_spawned_ones_close(ctx, runner):
    out = _hook(runner, "parallelRead")
    assert sorted(r["number"] for r in out["read"]) == ["A", "B", "C", "D"]
    assert all(r["labels"] == {"Case Type:": "Civil"} for r in out["read"])
    assert out["tabs"] == 3  # three different tabs did the work
    assert out["peakWindows"] >= out["before"] + 2
    assert out["after"] == out["before"]
