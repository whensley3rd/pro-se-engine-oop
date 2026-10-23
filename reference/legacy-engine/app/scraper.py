"""
Playwright-based scraper for NC Tyler eCourts (portal-nc.tylertech.cloud).

Connects to an existing Edge browser via CDP at the URL stored in Settings.
CAPTCHA is never automated – the app pauses and asks the user to solve it.

Architecture:
  1. Navigate to WorkspaceMode search page, fill form, submit.
  2. Set page-size dropdown to 200 so all results fit on one page.
  3. Parse every a.caseLink row → (case_number, roa_url, row_data).
  4. For each case navigate to its Register of Actions URL, wait for Angular,
     parse judge + events.  Write to SQLite immediately after each case.
  5. Diff against baseline; emit change records.

CLI usage (standalone test):
    python -m app.scraper --mode attorney --bar 12345 --status Pending --search-id 1
    python -m app.scraper --mode case_number --case "23CR012345-910" --search-id 1
    python -m app.scraper --mode party --first "John" --last "Doe" --search-id 1
    python -m app.scraper --mode date_range --start 2024-01-01 --end 2024-03-31 --search-id 1
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path as FsPath
from typing import Callable, Dict, List, Optional, Tuple

from playwright.sync_api import (
    sync_playwright, Page, Browser, BrowserContext,
    TimeoutError as PWTimeout,
)

from app import db, models, paths

log = logging.getLogger(__name__)

# Every Scraper._log message and every run traceback is mirrored here so it
# reaches debug.log (issue #15). The GUI log pane already shows these via the
# worker's log_cb, so its handler filters this logger out to avoid duplicates.
RUN_LOGGER_NAME = "scraper.run"
run_log = logging.getLogger(RUN_LOGGER_NAME)

PORTAL_HOST  = "https://portal-nc.tylertech.cloud"
PORTAL_BASE  = f"{PORTAL_HOST}/Portal"
SEARCH_URL   = f"{PORTAL_BASE}/Home/Dashboard/29"   # Smart Search

# Portal Case Status combobox values: (display label, portal code).
# Single source for both the GUI dropdown and the CLI --status flag.
CASE_STATUSES = [
    ("Pending", "PEND"),
    ("Active Reopened", "AR"),
    ("Closed", "CLO"),
    ("Complete", "CMP"),
    ("Completed", "COMP"),
    ("Disposed", "DIS"),
    ("Disposed - Dismissal on Order of Court", "DCTDS"),
    ("Disposed - Final Judgment No Trial", "DFJNT"),
    ("Disposed - Voluntary Dismissal", "DVOLD"),
    ("Disposed - Trial by Judge", "DTRJU"),
    ("Disposed - Trial by Jury", "DTRJR"),
    ("Filed", "FIL"),
    ("Inactive", "INA"),
    ("Appealed", "APL"),
    ("Archived", "ARCV"),
    ("Remanded", "REM"),
    ("Reopened", "REOP"),
    ("Stayed", "STAY"),
    ("Transfer to Another County", "TTAC"),
    ("Transferred to Superior Court", "TTSC"),
    ("Incompetent to Stand Trial", "IST"),
    ("Adjudicated Incompetent", "AINC"),
    ("Competency Restored", "CR"),
]


def resolve_case_status(text: str) -> str:
    """Map a status label or portal code to the portal code ('' passes through).

    Accepts either side of CASE_STATUSES, case-insensitively.
    Raises ValueError for anything unrecognized so a typo can't silently
    become an unfiltered search.
    """
    if not text:
        return ""
    needle = text.strip().lower()
    for label, code in CASE_STATUSES:
        if needle in (label.lower(), code.lower()):
            return code
    valid = ", ".join(label for label, _ in CASE_STATUSES)
    raise ValueError(f"Unknown case status {text!r}. Valid values: {valid}")


# ---------------------------------------------------------------------------
# Debug-Chrome auto-launch
# ---------------------------------------------------------------------------

_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def cdp_reachable(cdp_url: str, timeout: float = 2.0) -> bool:
    """True if a browser answers on the CDP endpoint (GET <cdp_url>/json/version)."""
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/version", timeout=timeout):
            return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def find_chrome() -> Optional[str]:
    """Path to chrome.exe, or None."""
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else "",
        shutil.which("chrome") or "",
        shutil.which("google-chrome") or "",
    ]
    return next((c for c in candidates if c and os.path.exists(c)), None)


def ensure_debug_browser(cdp_url: str, log: Callable[[str], None], wait_s: float = 30.0) -> None:
    """Start Chrome with remote debugging, opened to the portal search page, if CDP is down.

    Same dedicated profile as scripts/chrome-debug.bat (recent Chrome ignores the debug port
    on the default profile). Only launches for a local CDP URL; raises RuntimeError if the
    browser can't be started or never starts listening.
    """
    if cdp_reachable(cdp_url):
        return
    parsed = urllib.parse.urlparse(cdp_url)
    if (parsed.hostname or "") not in _LOCAL_HOSTS or not parsed.port:
        raise RuntimeError(f"Browser not reachable at {cdp_url} (not a local address, so it "
                           "was not auto-started).")
    exe = find_chrome()
    if not exe:
        raise RuntimeError("Chrome is not running with remote debugging and chrome.exe was not "
                           f"found to start it. Start it with scripts/chrome-debug.bat "
                           f"(port {parsed.port}).")
    profile = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                           "pro-se-engine", "chrome-debug")
    log(f"Debug Chrome not running at {cdp_url}; starting it (profile {profile}) …")
    subprocess.Popen([exe, f"--remote-debugging-port={parsed.port}",
                      f"--user-data-dir={profile}", SEARCH_URL])
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if cdp_reachable(cdp_url):
            log("Debug Chrome is up.")
            time.sleep(1.5)   # let the first tab finish opening
            return
        time.sleep(0.5)
    raise RuntimeError(f"Started Chrome but {cdp_url} did not come up within {wait_s:.0f}s.")


def docket_print_dest(settings: models.Settings) -> str:
    """Destination folder for docket-print runs.

    Settings.docket_print_folder wins. Fallback: the owner's requested location when run
    from source (Documents\\Legal\\White); a neutral Documents\\ProSe Engine\\Dockets in the
    packaged installer build.
    """
    configured = getattr(settings, "docket_print_folder", "")
    if configured:
        return configured
    if paths.is_frozen():
        return str(FsPath.home() / "Documents" / "ProSe Engine" / "Dockets")
    return str(FsPath.home() / "Documents" / "Legal" / "White")


# ---------------------------------------------------------------------------
# Internal data class – row data parsed from results page
# ---------------------------------------------------------------------------

@dataclass
class _ResultRow:
    case_number: str
    data_url: str       # absolute URL to Register of Actions page
    style: str = ""
    filed_date: str = ""
    case_type: str = ""
    status: str = ""
    location: str = ""


# ---------------------------------------------------------------------------
# Public callback types
# ---------------------------------------------------------------------------

LogCallback      = Callable[[str], None]
CaptchaCallback  = Callable[[], None]
ProgressCallback = Callable[[int, int], None]
CaseCallback     = Callable[[models.CaseRecord], None]


class ScraperAborted(Exception):
    pass


# ---------------------------------------------------------------------------
# Main scraping engine
# ---------------------------------------------------------------------------

BROWSER_CLOSED_MSG = ("The Chrome window or tab was closed during the run. "
                      "Reopen the portal in Chrome and run the search again.")


def is_browser_closed_error(exc: BaseException) -> bool:
    """Playwright reports a closed tab/context/browser as e.g.
    'Target page, context or browser has been closed'."""
    return "has been closed" in str(exc)


class Scraper:

    def __init__(
        self,
        settings: models.Settings,
        log_cb:      Optional[LogCallback]      = None,
        captcha_cb:  Optional[CaptchaCallback]  = None,
        progress_cb: Optional[ProgressCallback] = None,
        case_cb:     Optional[CaseCallback]     = None,
        stop_flag:   Optional[Callable[[], bool]] = None,
    ):
        self.settings     = settings
        self._log_cb      = log_cb
        self._captcha_cb  = captcha_cb  or (lambda: input("Solve CAPTCHA then press ENTER…"))
        self._progress_cb = progress_cb or (lambda d, t: None)
        self._case_cb     = case_cb     or (lambda c: None)
        self._stop        = stop_flag   or (lambda: False)
        self._pw          = None
        self._browser: Optional[Browser]        = None
        self._ctx:     Optional[BrowserContext] = None
        self._page:    Optional[Page]           = None
        self._dl_saved  = 0
        self._dl_failed = 0

    def _log(self, msg: str) -> None:
        """Send a message to the GUI callback (if any) and to debug.log."""
        run_log.info(msg)
        if self._log_cb:
            self._log_cb(msg)

    # ------------------------------------------------------------------ #
    # Browser                                                              #
    # ------------------------------------------------------------------ #

    def connect(self) -> None:
        ensure_debug_browser(self.settings.cdp_url, self._log)
        self._log(f"Connecting to browser at {self.settings.cdp_url} …")
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(self.settings.cdp_url)
        contexts = self._browser.contexts
        self._ctx = contexts[0] if contexts else self._browser.new_context()
        pages = self._ctx.pages
        # Prefer the Tyler portal tab if it already exists
        portal_pages = [p for p in pages if "tylertech" in (p.url or "")]
        self._page = portal_pages[0] if portal_pages else (pages[0] if pages else self._ctx.new_page())
        self._log(f"Browser connected. Active tab: {self._page.url}")

    def disconnect(self) -> None:
        try:
            self._pw.stop()
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Run entry point                                                      #
    # ------------------------------------------------------------------ #

    def run_search(self, search: models.SavedSearch) -> int:
        db.init_db()
        run = models.RunRecord(id=None, search_id=search.id)
        run_id = db.create_run(run)
        self._log(f"Run {run_id} started for search '{search.label}'")

        try:
            self.connect()
            self._dl_saved = self._dl_failed = 0
            rows = self._do_search(search)
            total = len(rows)
            self._log(f"Found {total} cases in result list.")

            changes = 0
            for idx, row in enumerate(rows):
                if self._stop():
                    raise ScraperAborted("User stopped the run.")
                self._progress_cb(idx, total)
                try:
                    record = self._scrape_case(row, search.id)
                    if record:
                        delta = self._diff_and_store(record, run_id)
                        changes += delta
                        self._case_cb(record)
                except Exception as exc:
                    if is_browser_closed_error(exc):
                        raise   # every remaining case would fail the same way
                    run_log.exception("Error scraping %s", row.case_number)
                    self._log(f"  ERROR on {row.case_number}: {exc}")

                if idx < total - 1:
                    delay = random.uniform(
                        self.settings.scrape_delay_min,
                        self.settings.scrape_delay_max,
                    )
                    self._log(f"  Waiting {delay:.1f}s …")
                    time.sleep(delay)

            self._progress_cb(total, total)

            if not db.has_baseline(search.id):
                db.set_baseline(search.id, run_id)
                self._log("First complete run – baseline set. Notifications suppressed.")
                changes = 0

            db.update_run(
                run_id,
                finished_at=datetime.now().isoformat(),
                cases_seen=total,
                changes_found=changes,
                status="complete",
            )
            self._log(f"Run {run_id} complete. Cases: {total}  Changes: {changes}  "
                      f"Documents: {self._dl_saved} saved, {self._dl_failed} failed.")
            if self._dl_failed and not self._dl_saved:
                self._log("ERROR: every document download failed this run — "
                          "check base_folder and the portal session before trusting results.")
        except ScraperAborted as exc:
            db.update_run(run_id, status="error", error_msg=str(exc),
                          finished_at=datetime.now().isoformat())
            self._log(f"Run aborted: {exc}")
        except Exception as exc:
            closed = is_browser_closed_error(exc)
            msg = BROWSER_CLOSED_MSG if closed else str(exc)
            db.update_run(run_id, status="error", error_msg=msg,
                          finished_at=datetime.now().isoformat())
            run_log.exception("Run %s failed", run_id)
            self._log(f"Run failed: {msg}")
            if closed:
                raise RuntimeError(msg) from exc
            raise
        finally:
            self.disconnect()

        return run_id

    def run_docket_print(self, search: models.SavedSearch, dest_folder: str) -> Tuple[int, int]:
        """Run the search; for every result save a full-docket PDF plus every
        document linked on the docket, under <dest>/Cases/CaseNo<number>/.

        Naming: YYYY-MM-DD-Docket-CaseNo<number>.pdf (today's date) for the
        docket; YYYY-MM-DD-<Description>-CaseNo<number>.pdf for each linked
        document, dated and described from its own docket entry.
        Returns (saved, failed) across dockets and documents.
        """
        from app import filestore
        dest = FsPath(dest_folder)
        dest.mkdir(parents=True, exist_ok=True)
        n_saved = n_failed = 0
        today = datetime.now().strftime('%Y-%m-%d')
        self._log(f"Docket print run for '{search.label}' -> {dest}")
        try:
            self.connect()
            rows = self._do_search(search)
            total = len(rows)
            self._log(f"Found {total} case(s).")
            for idx, row in enumerate(rows):
                if self._stop():
                    raise ScraperAborted("User stopped the run.")
                self._progress_cb(idx, total)
                try:
                    case_dir = filestore.docket_run_case_dir(dest, row.case_number)
                    marker = case_dir / "_complete.txt"
                    # Resume: a case finished in a prior run is skipped whole, so
                    # a crash partway through a long run costs only the unfinished
                    # cases on the next click — not the whole set over again.
                    if marker.exists():
                        self._log(f"  [{idx + 1}/{total}] {row.case_number}: already complete, skipping.")
                        continue

                    page = self._page
                    self._log(f"  [{idx + 1}/{total}] {row.case_number} …")
                    page.goto(row.data_url, wait_until="domcontentloaded", timeout=30_000)
                    self._handle_captcha_if_present()
                    try:
                        page.wait_for_selector(".roa-label", timeout=15_000)
                    except PWTimeout:
                        self._log(f"    WARNING: ROA labels not found for {row.case_number}")
                    # Events/hearings load via separate AJAX calls; without these
                    # waits the docket prints half-rendered and no document links
                    # are found (the links live inside these sections).
                    for sec_id in ("#case-events", "#hearings"):
                        try:
                            page.wait_for_selector(
                                f"{sec_id} .roa-event-info, {sec_id} .roa-pad-0",
                                timeout=8_000,
                            )
                        except PWTimeout:
                            pass  # section may be legitimately empty for this case

                    # 1. The docket itself. Enumerate document icons BEFORE the
                    # print control potentially navigates the page.
                    docs = self._enumerate_event_docs(page)
                    # Don't re-print a docket that already exists (CDP prints are
                    # never byte-identical, so a reprint would pile up v02 dupes).
                    existing_docket = list(case_dir.glob("*-Docket-CaseNo*.pdf"))
                    if existing_docket:
                        self._log(f"    docket already present ({existing_docket[0].name}); not reprinting")
                    else:
                        data = self._print_full_docket(page)
                        fname = filestore.docket_run_filename(today, 'Docket', row.case_number)
                        saved_path, _sha = filestore.save_pdf_bytes(case_dir / fname, data)
                        n_saved += 1
                        self._log(f"    saved {saved_path.name}")

                    # 2. Every document available on the docket.
                    public = [d for d in docs if not d.get("not_public")]
                    skipped = len(docs) - len(public)
                    self._log(f"    {len(docs)} document(s) on the docket"
                              + (f" ({skipped} non-public, skipped)" if skipped else ""))
                    used_names: dict = {}     # base name -> times seen this case
                    n_have = 0
                    for d in public:
                        if self._stop():
                            raise ScraperAborted("User stopped the run.")
                        base = filestore.docket_run_filename(
                            d.get("date", ""), d.get("description", "Document"),
                            row.case_number)
                        # Disambiguate two same-date/description docs within one
                        # docket so neither overwrites nor hides the other.
                        seen = used_names.get(base, 0)
                        used_names[base] = seen + 1
                        doc_name = base if seen == 0 else base[:-4] + f" ({seen + 1}).pdf"
                        # Per-document resume: already on disk from a prior run →
                        # don't re-click. Makes resuming a finished case nearly
                        # free and picks up only the documents actually missing.
                        if (case_dir / doc_name).exists():
                            n_have += 1
                            continue
                        doc_data = self._capture_doc_via_click(page, d["idx"])
                        if doc_data is None:
                            n_failed += 1
                            continue
                        try:
                            saved_path, _sha = filestore.save_pdf_bytes(case_dir / doc_name, doc_data)
                            n_saved += 1
                            self._log(f"      {saved_path.name}")
                        except Exception as exc:
                            n_failed += 1
                            run_log.exception("Document save failed")
                            self._log(f"      ERROR: save failed: {type(exc).__name__}: {exc}")
                        time.sleep(random.uniform(1, 2))
                    if n_have:
                        self._log(f"    {n_have} document(s) already on disk, kept.")

                    # Case finished cleanly — mark it so a resume skips it whole.
                    marker.write_text(
                        f"completed {datetime.now().isoformat(timespec='seconds')}\n"
                        f"public_documents={len(public)}\n",
                        encoding="utf-8",
                    )
                except ScraperAborted:
                    raise
                except Exception as exc:
                    if is_browser_closed_error(exc):
                        raise RuntimeError(BROWSER_CLOSED_MSG) from exc
                    n_failed += 1
                    run_log.exception("Docket print failed for %s", row.case_number)
                    self._log(f"    ERROR: docket print failed for {row.case_number}: "
                              f"{type(exc).__name__}: {exc}")
                if idx < total - 1:
                    delay = random.uniform(self.settings.scrape_delay_min,
                                           self.settings.scrape_delay_max)
                    time.sleep(delay)
            self._progress_cb(total, total)
            self._log(f"Docket print complete: {n_saved} saved, {n_failed} failed -> {dest}")
            if n_failed and not n_saved:
                self._log("ERROR: every docket print failed — check the portal "
                          "session before trusting this run.")
        finally:
            self.disconnect()
        return n_saved, n_failed

    # JS: enumerate the AngularJS document-viewer icons on the ROA page.
    # This portal has NO document anchors; each document is an <img> with an
    # ng-click handler that builds the URL and streams the PDF at click time.
    _ENUM_DOC_ICONS_JS = r"""() => {
        const imgs = Array.from(document.querySelectorAll(
            'img[ng-click*="onLaunchDocumentViewerEvent"]'));
        const skip = [
            /^\d{1,2}\/\d{1,2}\/\d{4}$/, /^Created[:\s]/i, /^Index\s*#/i,
            /^Filed\s+By:/i, /^Against:/i, /^Attorney\s/i, /^Plaintiff\s/i,
            /^Defendant\s/i, /^A document is available/i,
        ];
        return imgs.map((img, idx) => {
            const sc = window.angular ? window.angular.element(img).scope() : null;
            const ev = (sc && sc.event) ? sc.event : {};
            const box = img.closest('.roa-event-info-event') || img.closest('.roa-event-info');
            const lines = box ? box.innerText.split('\n').map(s => s.trim()).filter(Boolean) : [];
            const desc = lines.filter(l => !skip.some(p => p.test(l))).join(' ').trim();
            const notPublic = img.className.includes('not-allowed')
                || !!(ev && ev.DocumentNotForPublicViewFlag);
            return {
                idx,
                date: ev.Date || ev.EventDate || (ev.Event && ev.Event.Date) || '',
                description: desc || 'Document',
                not_public: notPublic,
            };
        });
    }"""

    def _enumerate_event_docs(self, page: Page) -> List[Dict]:
        """Return one entry per document-viewer icon: idx, date, description,
        not_public. idx is a positional handle for _capture_doc_via_click."""
        try:
            return page.evaluate(self._ENUM_DOC_ICONS_JS) or []
        except Exception as exc:
            self._log(f"    WARNING: could not enumerate document icons: "
                      f"{type(exc).__name__}: {exc}")
            return []

    def _capture_doc_via_click(self, page: Page, idx: int) -> Optional[bytes]:
        """Click the idx-th document icon and capture the PDF it streams.

        The icon opens a popup that 302-redirects to DisplayDoc then to an
        Embedded application/pdf URL, delivered as a browser download. We read
        the downloaded bytes and discard the temp file. Clicking never mutates
        the ROA page, so positional idx stays valid across calls.
        """
        icons = page.query_selector_all('img[ng-click*="onLaunchDocumentViewerEvent"]')
        if idx >= len(icons):
            return None
        popup = None
        try:
            with self._ctx.expect_page(timeout=15_000) as pop_info:
                icons[idx].click()
            popup = pop_info.value
            with popup.expect_download(timeout=45_000) as dl_info:
                pass  # download is already in flight from the redirect chain
            dl = dl_info.value
            data = FsPath(dl.path()).read_bytes()
            try:
                dl.delete()
            except Exception:
                pass
            if not data.startswith(b"%PDF-"):
                self._log("      WARNING: captured bytes are not a PDF")
            return data or None
        except Exception as exc:
            run_log.exception("Document capture failed")
            self._log(f"      ERROR: document capture failed: {type(exc).__name__}: {exc}")
            return None
        finally:
            if popup is not None:
                try:
                    popup.close()
                except Exception:
                    pass

    def _fetch_document(self, page: Page, href: str) -> Optional[bytes]:
        """Fetch a docket document's actual file bytes.

        Portal document links are typically direct PDF downloads (clicked by
        hand they open a new tab and land in the browser's Downloads folder
        under the server's filename). Printing such a link renders nothing,
        so:
          1. GET the URL through the browser context's cookie jar and keep
             the body when it is a PDF/binary.
          2. If the server forces a browser download, catch it in a throwaway
             tab and read the downloaded temp file.
          3. If the link is an HTML viewer page, fall back to printing the
             rendered page (the old behavior).
        """
        html_view = False
        try:
            resp = self._ctx.request.get(href, timeout=30_000)
            if resp.ok:
                body = resp.body()
                ctype = (resp.headers or {}).get("content-type", "").lower()
                if body.startswith(b"%PDF-") or "pdf" in ctype or "octet-stream" in ctype:
                    return body or None
                if "html" in ctype:
                    html_view = True
                elif body:
                    return body   # some other binary type; keep the real bytes
            else:
                self._log(f"      fetch returned HTTP {resp.status}; trying download capture")
        except Exception as exc:
            self._log(f"      fetch failed ({type(exc).__name__}); trying download capture")

        if not html_view:
            new_tab = None
            try:
                new_tab = self._ctx.new_page()
                with new_tab.expect_download(timeout=30_000) as dl_info:
                    try:
                        new_tab.goto(href, timeout=30_000)
                    except Exception:
                        pass   # goto aborts when a download starts — expected
                dl = dl_info.value
                data = FsPath(dl.path()).read_bytes()
                try:
                    dl.delete()
                except Exception:
                    pass
                return data
            except Exception as exc:
                self._log(f"      download capture failed ({type(exc).__name__}); printing page view")
            finally:
                if new_tab:
                    try:
                        new_tab.close()
                    except Exception:
                        pass

        return self._nav_to_pdf(page, href)

    def _print_full_docket(self, page: Page) -> bytes:
        """Capture a full-docket PDF for the ROA page currently loaded.

        Path 1: find the portal's Print control (preferring one whose text or
        title mentions 'all'), click it, and capture the print view it opens
        in a new tab. Path 2 (fallback): CDP-print the rendered ROA page
        itself. window.print is neutered first so no native dialog can hang
        the automated browser — CDP does the actual printing.
        """
        from app import filestore
        try:
            page.evaluate("window.print = function(){}")
        except Exception:
            pass

        handle = None
        try:
            candidates = page.query_selector_all(
                "a[title*='rint'], button[title*='rint'], "
                "a[aria-label*='rint'], button[aria-label*='rint'], "
                "a:has-text('Print'), button:has-text('Print')"
            )

            def _label(el) -> str:
                try:
                    return " ".join(filter(None, (
                        el.get_attribute("title"), el.get_attribute("aria-label"),
                        el.inner_text(),
                    ))).lower()
                except Exception:
                    return ""

            visible = [el for el in candidates if el.is_visible()]
            preferred = [el for el in visible if "all" in _label(el)]
            handle = (preferred or visible or [None])[0]
        except Exception:
            handle = None

        if handle is None:
            self._log("    no Print control found on ROA page; capturing page snapshot")
            return filestore.pdf_via_cdp(page)

        popup = None
        try:
            with self._ctx.expect_page(timeout=8_000) as pop_info:
                handle.click()
            popup = pop_info.value
            try:
                popup.evaluate("window.print = function(){}")
            except Exception:
                pass
            try:
                popup.wait_for_load_state("networkidle", timeout=10_000)
            except Exception:
                pass
            data = filestore.pdf_via_cdp(popup)
            self._log("    captured portal print view")
            return data
        except PWTimeout:
            # Click opened no new tab — either it navigated in place (the
            # current page is now the print view) or it was inert. Either
            # way the current page is the best available capture.
            self._log("    Print control opened no new tab; capturing current page")
            return filestore.pdf_via_cdp(page)
        except Exception as exc:
            self._log(f"    WARNING: print-view capture failed "
                      f"({type(exc).__name__}: {exc}); capturing page snapshot")
            return filestore.pdf_via_cdp(page)
        finally:
            if popup is not None:
                try:
                    popup.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------ #
    # Search form navigation                                               #
    # ------------------------------------------------------------------ #

    def _do_search(self, search: models.SavedSearch) -> List[_ResultRow]:
        page = self._page
        self._log(f"Navigating to {SEARCH_URL} …")
        page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=30_000)
        self._handle_captcha_if_present()

        mode   = search.mode
        params = search.params

        if mode == "party":
            # Party Name searches use the Last/First name fields; the portal hides and
            # disables #caseCriteria_SearchCriteria for this search type and requires BOTH
            # names (reference/portal/README.md: smartSearchPortlet.js "PartyName" config,
            # and the portal's "Please enter a last/first name" messages).
            if not params.get("last_name", "").strip() or not params.get("first_name", "").strip():
                raise RuntimeError("Party Name search needs both a last name and a first name "
                                   "(the portal requires both).")
            try:
                page.wait_for_selector("#caseCriteria_SearchBy", state="attached", timeout=15_000)
                page.wait_for_function(
                    "() => window.jQuery && jQuery('#caseCriteria_SearchBy').data('kendoComboBox')",
                    timeout=15_000)
            except PWTimeout:
                raise RuntimeError("Search form did not load – CAPTCHA may be blocking.")
        else:
            # Wait for the main search field to be ready
            try:
                page.wait_for_selector("#caseCriteria_SearchCriteria", timeout=15_000)
            except PWTimeout:
                raise RuntimeError("Search form did not load – CAPTCHA may be blocking.")

        self._log(f"  Search params: {params}")
        self._clear_form_fields(page)

        # Map GUI mode → portal SearchBy value (confirmed from live Kendo datasource)
        search_by_map = {
            "attorney":    "AttorneyBarNumber",
            "case_number": "CaseNumber",
            "party":       "PartyName",
            "date_range":  "SmartSearch",
        }

        # Fill main search criteria field
        if mode == "attorney":
            self._fill_by_id(page, "caseCriteria_SearchCriteria", params.get("bar_number", ""))
        elif mode == "case_number":
            self._fill_by_id(page, "caseCriteria_SearchCriteria", params.get("case_number", ""))

        # Always open advanced options to set search type and optional dates
        self._open_advanced(page)
        self._set_search_by(page, search_by_map.get(mode, "SmartSearch"))

        if mode == "party":
            # Name fields are disabled until the search type is PartyName.
            try:
                page.wait_for_selector("#caseCriteria_NameLast:not([disabled])",
                                       state="visible", timeout=8_000)
            except PWTimeout:
                raise RuntimeError("Party Name fields did not become available after "
                                   "selecting the Party Name search type.")
            self._fill_by_id(page, "caseCriteria_NameLast", params["last_name"].strip())
            self._fill_by_id(page, "caseCriteria_NameFirst", params["first_name"].strip())
            self._log(f"  Party name: {params['last_name'].strip()}, {params['first_name'].strip()}")

        start_date  = self._to_portal_date(params.get("start_date", ""))
        end_date    = self._to_portal_date(params.get("end_date", ""))
        case_type   = params.get("case_type", "")
        case_status = params.get("case_status", "")

        if start_date:
            self._fill_by_id(page, "caseCriteria.FileDateStart", start_date)
            self._log(f"  Filed from: {start_date}")
        if end_date:
            self._fill_by_id(page, "caseCriteria.FileDateEnd", end_date)
            self._log(f"  Filed to:   {end_date}")

        # Party filters in "Party Search Criteria": ids per reference/portal/README.md
        # (caseCriteria.DOBFrom / caseCriteria.DOBTo, MM/DD/YYYY).
        dob_from = self._to_portal_date(params.get("dob_from", ""))
        dob_to   = self._to_portal_date(params.get("dob_to", ""))
        if mode == "attorney" and (dob_from or dob_to):
            # Owner-confirmed: the portal rejects birth dates on a bar-number search.
            self._log("  WARNING: birth-date filters are not allowed with an attorney bar "
                      "number search; ignoring DOB from/to.")
            dob_from = dob_to = ""
        if dob_from:
            self._fill_by_id(page, "caseCriteria.DOBFrom", dob_from)
            self._log(f"  DOB from:   {dob_from}")
        if dob_to:
            self._fill_by_id(page, "caseCriteria.DOBTo", dob_to)
            self._log(f"  DOB to:     {dob_to}")
        if case_type:
            self._set_kendo_combo(page, "caseCriteria_CaseType", case_type)
            self._log(f"  Case type:  {case_type}")
        if case_status:
            self._set_kendo_combo(page, "caseCriteria_CaseStatus", case_status)
            self._log(f"  Case status:{case_status}")

        self._log("Submitting search …")
        submit = page.query_selector("#btnSSSubmit")
        if submit and submit.is_visible():
            submit.click()
        else:
            raise RuntimeError("Search submit button not found or not visible.")

        # Portal navigates to WorkspaceMode?p=0 and loads results via AJAX.
        # Wait for the workspace URL, then wait for the loading spinner to clear.
        try:
            page.wait_for_url("**/WorkspaceMode*", timeout=20_000)
        except PWTimeout:
            pass   # might already be there

        self._log("Waiting for results to load …")
        try:
            # Wait for loading indicator to appear (confirms results are incoming)
            page.wait_for_selector(".loading", timeout=10_000)
        except PWTimeout:
            pass   # spinner may have already gone

        try:
            # Now wait for it to disappear
            page.wait_for_selector(".loading", state="hidden", timeout=60_000)
        except PWTimeout:
            self._log("WARNING: loading spinner did not clear after 60s.")

        self._handle_captcha_if_present()

        try:
            page.wait_for_selector("a.caseLink", timeout=15_000)
        except PWTimeout:
            self._log("WARNING: no case links found – search may have returned 0 results.")

        return self._collect_all_rows(page)

    # Text inputs this scraper fills; ids from reference/portal/smart_search_form_excerpt.html.
    # The portal restores the previous search, so anything not cleared here would be
    # submitted with the next search (e.g. an old case number in a date-range search).
    _MANAGED_TEXT_IDS = (
        "caseCriteria_SearchCriteria", "caseCriteria_NameLast", "caseCriteria_NameFirst",
        "caseCriteria_NameMiddle", "caseCriteria.FileDateStart", "caseCriteria.FileDateEnd",
        "caseCriteria.DOBFrom", "caseCriteria.DOBTo",
    )
    _MANAGED_COMBO_IDS = ("caseCriteria_CaseType", "caseCriteria_CaseStatus")

    def _clear_form_fields(self, page: Page) -> None:
        """Blank every field this scraper manages so a previous search can't leak in.
        Done in the page (not via fill) because some of these are hidden or disabled
        depending on the search type."""
        result = page.evaluate("""([textIds, comboIds]) => {
            let cleared = 0;
            for (const id of textIds) {
                const el = document.getElementById(id);
                if (el && el.value) {
                    el.value = "";
                    el.dispatchEvent(new Event("input", {bubbles: true}));
                    el.dispatchEvent(new Event("change", {bubbles: true}));
                    cleared++;
                }
            }
            if (window.jQuery) {
                for (const id of comboIds) {
                    const w = jQuery("#" + id).data("kendoComboBox");
                    if (w && w.value()) { w.value(""); w.trigger("change"); cleared++; }
                }
            }
            return cleared;
        }""", [list(self._MANAGED_TEXT_IDS), list(self._MANAGED_COMBO_IDS)])
        if result:
            self._log(f"  Cleared {result} leftover field(s) from a previous search.")

    def _fill_by_id(self, page: Page, field_id: str, value: str) -> None:
        """Fill an input by id; selector handles both underscore and dot variants."""
        el = page.query_selector(f"#{field_id}") or page.query_selector(f"[id='{field_id}']")
        if el:
            el.fill(value)
        else:
            self._log(f"  WARNING: field #{field_id} not found.")

    def _open_advanced(self, page: Page) -> None:
        """Click #AdvOptions to expand the advanced panel."""
        # Check if panel is already open (FileDateStart becomes visible when expanded)
        date_start = page.query_selector("[id='caseCriteria.FileDateStart']")
        if date_start and date_start.is_visible():
            return
        adv_link = (
            page.query_selector("#AdvOptions")
            or page.query_selector("a[id*='Adv']")
            or page.query_selector("a:has-text('Advanced Filtering')")
        )
        if adv_link and adv_link.is_visible():
            adv_link.click()
            try:
                page.wait_for_selector("[id='caseCriteria.FileDateStart']",
                                       state="visible", timeout=5_000)
            except PWTimeout:
                self._log("  WARNING: advanced panel did not expand.")
        else:
            self._log("  WARNING: #AdvOptions link not found.")

    def _to_portal_date(self, date_str: str) -> str:
        """Convert YYYY-MM-DD or MM/DD/YYYY to the portal's required MM/DD/YYYY format."""
        if not date_str:
            return ""
        if "/" in date_str:
            return date_str   # already MM/DD/YYYY
        try:
            from datetime import datetime
            return datetime.strptime(date_str, "%Y-%m-%d").strftime("%m/%d/%Y")
        except ValueError:
            return date_str

    def _set_kendo_combo(self, page: Page, field_id: str, value: str) -> None:
        """Set a Kendo ComboBox value by field id."""
        escaped_value = value.replace('"', '\\"')
        result = page.evaluate(f"""() => {{
            const input = document.querySelector("#{field_id}");
            if (!input || !window.jQuery) return "no-jquery-or-input";
            const widget = jQuery(input).data("kendoComboBox");
            if (!widget) return "no-widget";
            widget.value("{escaped_value}");
            widget.trigger("change");
            return "set:" + widget.value();
        }}""")
        self._log(f"  {field_id}: {result}")

    def _set_search_by(self, page: Page, value: str) -> None:
        """Set the 'Filter by Search Type' Kendo combobox (e.g. 'AttorneyBarNumber')."""
        result = page.evaluate(f"""() => {{
            const input = document.querySelector("[name='caseCriteria.SearchBy']");
            if (!input || !window.jQuery) return "no-jquery-or-input";
            const widget = jQuery(input).data("kendoComboBox");
            if (!widget) return "no-widget";
            const current = widget.value();
            if (current === "{value}") return "already-" + current;
            widget.value("{value}");
            widget.trigger("change");
            return "set-to-" + widget.value();
        }}""")
        self._log(f"  SearchBy: {result}")

    # ------------------------------------------------------------------ #
    # Results collection                                                   #
    # ------------------------------------------------------------------ #

    def _report_empty_results(self, page: Page) -> None:
        """A zero-result run can be zero matches or a rejected form. Log the
        portal's own message and save a screenshot so the two can be told apart.

        Selector basis: reference/portal/smart_search_form_excerpt.html has the
        form's summary as <div data-valmsg-summary="true"><span>One or more fields
        was completed incorrectly:</span><ul>...</ul></div>. We read its <li> text.
        Which class/visibility the portal gives it after a rejected submit is not
        in the saved source, so we do not filter on that; the screenshot is the
        fallback when no text is found."""
        try:
            messages = page.evaluate("""() => Array.from(
                document.querySelectorAll('[data-valmsg-summary="true"] li')
            ).map(li => li.textContent.trim()).filter(t => t)""") or []
        except Exception as exc:
            messages = []
            self._log(f"  Could not read portal validation message: {type(exc).__name__}: {exc}")
        if messages:
            self._log("  Portal rejected the search: " + " | ".join(messages))
        else:
            self._log("  No validation message found on the page "
                      "(likely zero matches, or the message is outside the form summary).")
        try:
            shot = paths.app_data_dir() / f"no-results-{datetime.now():%Y%m%d-%H%M%S}.png"
            page.screenshot(path=str(shot))
            self._log(f"  Screenshot saved: {shot}")
        except Exception as exc:
            self._log(f"  Could not save screenshot: {type(exc).__name__}: {exc}")

    # Per-person result grids. Source: the saved SmartSearchResults page (issue #12):
    # each person gets a card with its own nested grid <div id="CaseResultsGrid_<PartyId>">,
    # its own server-side pager (10/page), its own "a - b of N items" label, and a
    # <a title="Go to the next page"> link that gets class k-state-disabled on the last page.
    _GRID_SELECTOR = 'div[id^="CaseResultsGrid_"]'

    def _collect_all_rows(self, page: Page) -> List[_ResultRow]:
        """Collect every case from every per-person grid, paging each grid on its own.

        A Party Name search groups cases per person and each group has its own pager
        (e.g. "1 - 10 of 15 items"), so a single page-wide pager read misses cases
        (issue #12). If the page has no per-person grids, fall back to the old
        single-pager logic."""
        grid_ids: List[str] = page.evaluate(
            "(sel) => Array.from(document.querySelectorAll(sel)).map(g => g.id)",
            self._GRID_SELECTOR) or []
        if not grid_ids:
            self._log("  No per-person result grids found; using the single-pager fallback.")
            return self._collect_rows_single_pager(page)

        rows: List[_ResultRow] = []
        seen: set = set()
        expected = 0
        for g_idx, gid in enumerate(grid_ids, 1):
            scope = f"#{gid}"
            total = self._grid_total(page, scope)
            expected += total
            got = 0
            guard = max(1, math.ceil(total / 10)) + 1     # pageSize is 10 in the portal's grid config
            for page_no in range(1, guard + 1):
                batch = self._parse_result_rows(page, scope)
                got += len(batch)
                for r in batch:
                    if r.case_number not in seen:
                        seen.add(r.case_number)
                        rows.append(r)
                self._log(f"  Group {g_idx}/{len(grid_ids)}: page {page_no}, {got} of {total} cases")
                if got >= total or not self._grid_next_page(page, scope):
                    break
                self._handle_captcha_if_present()
            if got < total:
                self._log(f"  WARNING: group {g_idx} collected {got} of {total} cases.")

        self._log(f"  Collected {len(rows)} unique cases from {len(grid_ids)} group(s) "
                  f"(groups listed {expected} in total).")
        return rows

    def _grid_total(self, page: Page, scope: str) -> int:
        """The N in a grid's own "a - b of N items" label; falls back to the rows shown."""
        return page.evaluate(r"""(scope) => {
            const g = document.querySelector(scope);
            if (!g) return 0;
            const info = g.querySelector('.k-pager-info');
            const m = info && info.innerText.match(/of\s+(\d+)/i);
            return m ? parseInt(m[1]) : g.querySelectorAll('a.caseLink').length;
        }""", scope) or 0

    def _grid_next_page(self, page: Page, scope: str) -> bool:
        """Click this grid's "next page" link and wait for its rows to change.
        False if there is no next page or the grid never reloaded."""
        first_cn = page.evaluate(
            "(scope) => { const el = document.querySelector(scope + ' a.caseLink'); "
            "return el ? el.textContent.trim() : ''; }", scope)
        clicked = page.evaluate("""(scope) => {
            const g = document.querySelector(scope);
            const next = g && g.querySelector('.k-pager-wrap a[title="Go to the next page"]');
            if (!next || next.classList.contains('k-state-disabled')) return false;
            next.click();
            return true;
        }""", scope)
        if not clicked:
            return False
        try:
            page.wait_for_function(
                "([scope, old]) => { const el = document.querySelector(scope + ' a.caseLink'); "
                "return el && el.textContent.trim() !== old; }",
                arg=[scope, first_cn], timeout=15_000)
        except PWTimeout:
            self._log(f"  WARNING: next page of {scope} did not load in time.")
            return False
        return True

    def _collect_rows_single_pager(self, page: Page) -> List[_ResultRow]:
        """Fallback for a results page without per-person grids: read the one pager's
        total from the page text, then click page-number links (Kendo
        dataSource.total() is unreliable on this portal — the server sends back
        total=1 regardless)."""

        # Read the real total from server-rendered pager text, e.g. "1 - 10 of 33 items"
        total_items: int = page.evaluate(r"""() => {
            const m = document.body.innerText.match(/\d+\s*[-–]\s*\d+\s+of\s+(\d+)/i);
            return m ? parseInt(m[1]) : document.querySelectorAll('a.caseLink').length;
        }""") or 0

        items_per_page = len(page.query_selector_all("a.caseLink"))
        if items_per_page == 0:
            self._log("  No case links found on results page.")
            self._report_empty_results(page)
            return []

        total_pages = max(1, math.ceil(total_items / items_per_page))
        self._log(f"  Pager: {total_items} items, {items_per_page}/page → {total_pages} pages")

        rows: List[_ResultRow] = []
        for page_num in range(1, total_pages + 1):
            if page_num > 1:
                # Capture first link before navigating so we can detect reload
                first_cn = page.evaluate(
                    "() => { const el = document.querySelector('a.caseLink'); "
                    "return el ? el.textContent.trim() : ''; }"
                )
                escaped = first_cn.replace("'", "\\'")

                nav = page.evaluate(f"""() => {{
                    // Click the numbered page link in the Kendo pager
                    const numLinks = document.querySelectorAll(
                        '.k-pager-numbers .k-link, .k-pager-numbers a'
                    );
                    for (const a of numLinks) {{
                        if (a.textContent.trim() === '{page_num}') {{
                            a.click();
                            return 'page-num:{page_num}';
                        }}
                    }}
                    // Fallback: click the "next" nav button (3rd of 4 nav buttons)
                    const navBtns = Array.from(document.querySelectorAll(
                        '.k-pager-wrap a.k-pager-nav, .k-pager-wrap a.k-link.k-pager-nav'
                    ));
                    const nextBtn = navBtns.find(a =>
                        /next/i.test(a.title || a.getAttribute('aria-label') || '')
                    ) || (navBtns.length >= 3 ? navBtns[2] : null);
                    if (nextBtn) {{ nextBtn.click(); return 'next-btn'; }}
                    return 'no-nav-found';
                }}""")
                self._log(f"  Page nav {page_num}: {nav}")

                try:
                    page.wait_for_function(
                        f"() => {{ const el = document.querySelector('a.caseLink'); "
                        f"return el && el.textContent.trim() !== '{escaped}'; }}",
                        timeout=15_000,
                    )
                except PWTimeout:
                    self._log(f"  WARNING: page {page_num} navigation timed out.")
                self._handle_captcha_if_present()

            self._log(f"  Collecting results page {page_num}/{total_pages} …")
            batch = self._parse_result_rows(page)
            rows.extend(batch)
            self._log(f"    Got {len(batch)} rows (total so far: {len(rows)})")

        return rows

    def _parse_result_rows(self, page: Page, scope: str = "") -> List[_ResultRow]:
        """Rows for every a.caseLink on the page, or only those inside `scope`."""
        links = page.query_selector_all(f"{scope} a.caseLink".strip())
        rows: List[_ResultRow] = []
        seen: set = set()

        for link in links:
            cn = link.inner_text().strip()
            if not cn or cn in seen:
                continue
            seen.add(cn)

            raw_url = link.get_attribute("data-url") or ""
            roa_url = (PORTAL_HOST + raw_url) if raw_url.startswith("/") else raw_url

            # Walk up to the <tr> to grab sibling cells
            row_el = link.evaluate_handle("el => el.closest('tr')")

            def _cell(cls: str) -> str:
                el = page.evaluate(
                    f"row => {{ const c = row.querySelector('td.{cls}'); return c ? c.innerText.trim() : ''; }}",
                    row_el,
                )
                return el or ""

            style_el = page.evaluate(
                "row => { const c = row.querySelector('.big-search-type'); "
                "return c ? (c.getAttribute('title') || c.innerText.trim()) : ''; }",
                row_el,
            )

            rows.append(_ResultRow(
                case_number=cn,
                data_url=roa_url,
                style=style_el or "",
                filed_date=_cell("party-case-filedate"),
                case_type=_cell("party-case-type"),
                status=_cell("party-case-status"),
                location=_cell("party-case-location"),
            ))

        return rows

    # ------------------------------------------------------------------ #
    # Case detail (Register of Actions)                                    #
    # ------------------------------------------------------------------ #

    def _scrape_case(self, row: _ResultRow, search_id: int) -> Optional[models.CaseRecord]:
        page = self._page
        self._log(f"  Opening {row.case_number} …")
        page.goto(row.data_url, wait_until="domcontentloaded", timeout=30_000)
        self._handle_captcha_if_present()

        # Wait for Angular to render ROA sections (they load independently via AJAX)
        try:
            page.wait_for_selector(".roa-label", timeout=15_000)
        except PWTimeout:
            self._log(f"    WARNING: ROA labels not found for {row.case_number}")
        # Also wait for the events and hearings sections to populate
        for sec_id in ("#case-events", "#hearings"):
            try:
                page.wait_for_selector(
                    f"{sec_id} .roa-event-info, {sec_id} .roa-pad-0",
                    timeout=8_000,
                )
            except PWTimeout:
                pass  # section may be empty for this case

        now = datetime.now().isoformat()

        # Build label→value map from the first occurrence of each label
        lv = self._roa_label_values(page)

        # Normalise status: "03/31/2026 · Pending" → "Pending"
        raw_status = lv.get("Case\xa0Status:") or lv.get("Case Status:") or row.status
        status = re.sub(r"^\d{2}/\d{2}/\d{4}\s*[·\xa0\s]+", "", raw_status).strip()
        if not status:
            status = row.status

        location  = lv.get("Location:")  or lv.get("Location")  or row.location
        filed_date = lv.get("Filed on:") or lv.get("Filed on")  or row.filed_date
        case_type  = lv.get("Case\xa0Type:") or lv.get("Case Type:") or row.case_type

        judge = self._parse_judge(page)
        events = self._parse_events(page)

        record = models.CaseRecord(
            id=None,
            search_id=search_id,
            case_number=row.case_number,
            style=row.style,
            case_type=case_type,
            status=status,
            filed_date=filed_date,
            location=location,
            judge=judge,
            events_json=json.dumps(events, ensure_ascii=False),
            first_seen_at=now,
            last_seen_at=now,
        )

        db.upsert_case(record)
        self._log(f"    Saved: {row.case_number} | {status} | judge={judge} | {len(events)} events")

        if self.settings.base_folder:
            try:
                saved, failed = self._download_documents(page, record)
                self._dl_saved  += saved
                self._dl_failed += failed
            except Exception as exc:
                # A crash here means we saved nothing for this case — say so loudly.
                self._dl_failed += 1
                run_log.exception("Document download crashed for %s", record.case_number)
                self._log(f"    ERROR: document download crashed for "
                          f"{record.case_number}: {type(exc).__name__}: {exc}")

        return record

    # ------------------------------------------------------------------ #
    # Document download                                                    #
    # ------------------------------------------------------------------ #

    def _download_documents(self, page: Page, record: models.CaseRecord) -> Tuple[int, int]:
        """Download docket PDF and all event/hearing document links for a case.

        Returns (saved, failed) counts so the run summary can report them.
        """
        from app import filestore
        base = self.settings.base_folder
        docket_dir, events_dir, hearings_dir = filestore.ensure_case_dirs(base, record.case_number)
        now = datetime.now().isoformat(timespec="seconds")
        n_saved = n_failed = 0

        # Docket: print current ROA page as PDF
        self._log(f"    Saving docket PDF …")
        try:
            data = filestore.pdf_via_cdp(page)
            fname = filestore.docket_filename(record.case_number)
            saved, sha = filestore.save_pdf_bytes(docket_dir / fname, data)
            filestore.update_csv_index(base, {
                "CaseNumber": record.case_number, "County": record.location,
                "Caption": record.style, "Category": "Docket",
                "Description": "Register of Actions", "JudicialOfficer": record.judge,
                "DownloadedDateTime": now, "SourceUrl": page.url,
                "LocalPath": str(saved), "SHA256": sha,
            })
            self._log(f"      {saved.name}")
            n_saved += 1
        except Exception as exc:
            n_failed += 1
            run_log.exception("Docket PDF failed")
            self._log(f"      ERROR: docket PDF failed: {type(exc).__name__}: {exc}")

        # Event document icons (AngularJS ng-click, captured via click).
        docs = self._enumerate_event_docs(page)
        public = [d for d in docs if not d.get("not_public")]
        skipped = len(docs) - len(public)
        self._log(f"    {len(docs)} document(s) found"
                  + (f" ({skipped} non-public, skipped)" if skipped else ""))
        for d in public:
            if self._stop():
                break
            date  = d.get("date", "")
            desc  = d.get("description", "Document")
            fname = filestore.event_filename(record.case_number, date, "", desc, "")
            dest_dir = events_dir
            cat      = "Case Event"
            self._log(f"    [{cat}] {desc[:50]} …")
            data = self._capture_doc_via_click(page, d["idx"])
            if data is None:
                n_failed += 1
                continue
            try:
                saved, sha = filestore.save_pdf_bytes(dest_dir / fname, data)
                filestore.update_csv_index(base, {
                    "CaseNumber": record.case_number, "County": record.location,
                    "Caption": record.style, "Category": cat,
                    "EventDate": date, "EventIndex": "",
                    "Description": desc, "CreatedDateTime": "",
                    "JudicialOfficer": record.judge,
                    "DownloadedDateTime": datetime.now().isoformat(timespec="seconds"),
                    "SourceUrl": page.url, "LocalPath": str(saved), "SHA256": sha,
                })
                self._log(f"      {saved.name}")
                n_saved += 1
            except Exception as exc:
                n_failed += 1
                run_log.exception("Document save failed")
                self._log(f"      ERROR: save failed: {type(exc).__name__}: {exc}")
            time.sleep(random.uniform(1, 2))

        self._log(f"    Downloads for {record.case_number}: {n_saved} saved, {n_failed} failed.")
        return n_saved, n_failed

    def _find_doc_links(self, page: Page) -> List[Dict]:
        """Return metadata for every document download link on the ROA page."""
        return page.evaluate(r"""() => {
            const results = [];
            const seen = new Set();

            function processSection(sectionId, sectionType) {
                const section = document.querySelector(sectionId);
                if (!section) return;
                section.querySelectorAll('.roa-event-info-event').forEach(div => {
                    const anchors = Array.from(div.querySelectorAll('a'));
                    const docAnchors = anchors.filter(a => {
                        const t = (a.textContent || '').trim().toLowerCase();
                        const h = a.href || '';
                        return t.includes('click here') || t.includes('view the document') ||
                               t.includes('view the documents') ||
                               /documentid/i.test(h) || /\/document\//i.test(h);
                    });
                    if (!docAnchors.length) return;

                    const text = div.innerText || '';
                    const lines = text.split('\n').map(l => l.trim()).filter(Boolean);
                    const dateLine = lines.find(l => /^\d{1,2}\/\d{1,2}\/\d{4}$/.test(l)) || '';
                    const idxM   = text.match(/Index\s*#\s*(\d+)/i);
                    const creM   = text.match(/(?:Created[:\s]+)?(\d{1,2}\/\d{1,2}\/\d{4}\s+\d{1,2}:\d{2}\s*(?:AM|PM))/i);
                    const skipRe = [
                        /^\d{1,2}\/\d{1,2}\/\d{4}$/,
                        /^[Aa]\s+document/,/^[Dd]ocuments\s+are/,
                        /^Click\s+here/i,/^Created[:\s]/i,/^Index\s*#/i,
                        /^Charges:/i,/^Filed\s+By:/i,/^Filing/i,/^\d+\.\s/,
                    ];
                    const descLines = lines.filter(l => !skipRe.some(p => p.test(l)));
                    const description = descLines.join(' ').trim();

                    docAnchors.forEach(a => {
                        const href = a.href || '';
                        if (!href || seen.has(href)) return;
                        seen.add(href);
                        results.push({
                            sectionType,
                            href,
                            date: dateLine,
                            index: idxM ? idxM[1] : '',
                            description: description || 'Document',
                            created: creM ? creM[1].trim() : '',
                        });
                    });
                });
            }

            processSection('#case-events', 'event');
            processSection('#hearings', 'hearing');
            return results;
        }""") or []

    def _nav_to_pdf(self, page: Page, url: str) -> Optional[bytes]:
        """Open url in a new tab, capture as PDF via CDP, close the tab."""
        from app import filestore
        new_tab = None
        try:
            new_tab = self._ctx.new_page()
            new_tab.goto(url, wait_until="domcontentloaded", timeout=30_000)
            try:
                new_tab.wait_for_load_state("networkidle", timeout=10_000)
            except Exception:
                pass
            return filestore.pdf_via_cdp(new_tab)
        except Exception as exc:
            self._log(f"      WARNING: PDF capture failed: {exc}")
            return None
        finally:
            if new_tab:
                try:
                    new_tab.close()
                except Exception:
                    pass

    def _roa_label_values(self, page: Page) -> Dict[str, str]:
        """Return first-occurrence label→value map from .roa-label/.roa-value pairs."""
        labels = page.query_selector_all(".roa-label")
        values = page.query_selector_all(".roa-value")
        result: Dict[str, str] = {}
        for lbl, val in zip(labels, values):
            k = lbl.inner_text().strip()
            if k and k not in result:
                result[k] = val.inner_text().strip()
        return result

    def _parse_judge(self, page: Page) -> str:
        """Extract judge name from Hearings section."""
        h_toolbar = page.query_selector("#hearings")
        if not h_toolbar:
            return ""
        section = h_toolbar.evaluate_handle("el => el.closest('section')")
        text = page.evaluate("el => el.innerText", section)
        m = re.search(r"Judicial Officer:\s*([A-Z][A-Z ,\.]+)", text)
        return m.group(1).strip() if m else ""

    def _parse_events(self, page: Page) -> List[Dict]:
        """Parse Case Events from .roa-event-info-event divs."""
        events: List[Dict] = []
        seen_indices: set = set()

        event_divs = page.query_selector_all(".roa-event-info-event")
        for div in event_divs:
            text = div.inner_text().strip()
            if not text:
                continue

            # Extract Index # to deduplicate (portal renders each event twice)
            idx_m = re.search(r"Index\s*#\s*(\d+)", text)
            if idx_m:
                idx = idx_m.group(1)
                if idx in seen_indices:
                    continue
                seen_indices.add(idx)

            lines = [l.strip() for l in text.splitlines() if l.strip()]
            date = lines[0] if lines else ""
            # Strip lone icon characters (non-alphanumeric single chars)
            desc_lines = [l for l in lines[1:] if len(l) > 1 or l.isalnum()]
            description = " | ".join(desc_lines) if desc_lines else ""

            events.append({"date": date, "description": description})

        return events

    # ------------------------------------------------------------------ #
    # CAPTCHA detection                                                    #
    # ------------------------------------------------------------------ #

    def _handle_captcha_if_present(self) -> None:
        page = self._page

        captcha_indicators = [
            "#amzn-captcha-verify-button",
            "button[id*='captcha']",
            "iframe[src*='recaptcha']",
            "iframe[src*='hcaptcha']",
            ".g-recaptcha",
            "#captcha",
            "input[name='captcha']",
        ]

        detected = False

        title = page.title().lower()
        if any(w in title for w in ("captcha", "human verification", "verify")):
            detected = True

        if not detected:
            for sel in captcha_indicators:
                try:
                    el = page.query_selector(sel)
                    if el and el.is_visible():
                        detected = True
                        break
                except Exception:
                    pass

        if detected:
            self._log("CAPTCHA detected – waiting for user to solve …")
            self._captcha_cb()
            # After user solves, wait for the page to settle
            try:
                page.wait_for_load_state("domcontentloaded", timeout=15_000)
            except PWTimeout:
                pass
            self._log("CAPTCHA resolved, continuing.")

    # ------------------------------------------------------------------ #
    # Change detection                                                     #
    # ------------------------------------------------------------------ #

    def _diff_and_store(self, new: models.CaseRecord, run_id: int) -> int:
        old = db.get_case(new.search_id, new.case_number)
        if old is None or old.baseline_run == 0:
            return 0

        changes = 0
        now = datetime.now().isoformat()

        def record_change(ctype: str, old_val, new_val) -> None:
            nonlocal changes
            db.insert_change(models.ChangeRecord(
                id=None, run_id=run_id, case_number=new.case_number,
                change_type=ctype,
                old_value=str(old_val) if old_val is not None else None,
                new_value=str(new_val) if new_val is not None else None,
                detected_at=now,
            ))
            changes += 1
            self._log(f"    CHANGE [{ctype}] {new.case_number}: '{old_val}' → '{new_val}'")

        if old.status    != new.status:    record_change("status",    old.status,    new.status)
        if old.filed_date != new.filed_date: record_change("filed_date", old.filed_date, new.filed_date)
        if old.location  != new.location:  record_change("location",  old.location,  new.location)
        if old.judge     != new.judge:     record_change("judge",     old.judge,     new.judge)

        new.refresh_hashes()
        if old.row_hash    and old.row_hash    != new.row_hash:
            record_change("row_hash",    old.row_hash,    new.row_hash)
        if old.detail_hash and old.detail_hash != new.detail_hash:
            record_change("detail_hash", old.detail_hash, new.detail_hash)

        return changes


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _cli_main() -> None:
    import argparse
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser(description="NC Tyler eCourts scraper (standalone)")
    parser.add_argument("--mode", required=True,
                        choices=["attorney", "case_number", "party", "date_range"])
    parser.add_argument("--search-id", type=int, default=None)
    parser.add_argument("--bar")
    parser.add_argument("--case")
    parser.add_argument("--first")
    parser.add_argument("--last")
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--status",
                        help="Restrict to a portal case status, by label or code "
                             "(e.g. 'Pending' or 'PEND'). Omit for all statuses.")
    parser.add_argument("--dob-from", help="Date of Birth From (YYYY-MM-DD or MM/DD/YYYY).")
    parser.add_argument("--dob-to", help="Date of Birth To (YYYY-MM-DD or MM/DD/YYYY).")
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    args = parser.parse_args()

    if args.mode == "attorney" and (args.dob_from or args.dob_to):
        parser.error("--dob-from/--dob-to can't be used with --mode attorney "
                     "(the portal rejects birth dates on a bar-number search).")

    try:
        case_status = resolve_case_status(args.status or "")
    except ValueError as exc:
        parser.error(str(exc))

    db.init_db()
    settings = db.load_settings()
    settings.cdp_url = args.cdp_url

    mode = args.mode
    if mode == "attorney":
        params: dict = {"bar_number": args.bar or ""}
    elif mode == "case_number":
        params = {"case_number": args.case or ""}
    elif mode == "party":
        params = {"last_name": args.last or "", "first_name": args.first or ""}
    else:
        params = {"start_date": args.start or "", "end_date": args.end or ""}

    if case_status:
        params["case_status"] = case_status
    if args.dob_from:
        params["dob_from"] = args.dob_from
    if args.dob_to:
        params["dob_to"] = args.dob_to

    label = f"CLI-{mode}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    search = models.SavedSearch(id=args.search_id, mode=mode, label=label, params=params)
    if search.id is None:
        search.id = db.upsert_search(search)

    scraper = Scraper(settings=settings)
    run_id = scraper.run_search(search)
    print(f"\nDone. run_id={run_id}")


if __name__ == "__main__":
    _cli_main()
