"""nccourts.gov-backed implementation of ``contracts.FormsDownloader``.

Ported from ``pro-se-litigation-engine/app/forms_scraper.py``: the two Drupal
listings (statewide AOC forms, per-county local rules and forms), ``?page=N``
pagination, the county filter, the detail page, PDF discovery, the
title-to-filename rule and skip-existing. Four things changed on purpose:

* ``dest_folder`` is never created; a missing folder is ``RootNotFoundError``.
* An unknown county is ``UnknownCountyError`` before any request. The
  original silently dropped the filter and fetched every county.
* A listing that cannot be fetched or parsed raises ``FormsSiteError``
  instead of quietly returning ``(0, 0)``; ``stop()`` raises
  ``FormsAbortedError`` instead of breaking out of the loop.
* Documents are fetched one at a time rather than on a six-thread pool, so
  ``failed`` keeps listing order, progress is monotonic and ``stop()`` is
  honoured promptly.

HTTP lives behind ``_FormsTransport``. ``_RequestsTransport`` is the
production one; the contract tests drive the downloader through a fake site
(``tests/forms_fake.py``) that serves the same HTML shapes, so pagination,
listing and detail parsing, PDF discovery, naming and skip-existing all run
for real in the tests.
"""

from __future__ import annotations

import html
import re
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urljoin

from contracts import (
    FORMS_PHASE_DOCUMENT,
    FORMS_PHASE_LISTING,
    NC_COUNTIES,
    CaseRegistry,
    FormsAbortedError,
    FormsDownloader,
    FormsDownloadReport,
    FormsListing,
    FormsSiteError,
    Progress,
    ProgressCallback,
    RootNotFoundError,
    Session,
    StopCheck,
    StorageError,
    UnknownCountyError,
    UserAuthenticator,
)

_BASE_URL = "https://www.nccourts.gov"
_LISTING_URLS: dict[FormsListing, str] = {
    FormsListing.AOC_FORMS: _BASE_URL + "/documents/forms",
    FormsListing.LOCAL_RULES: _BASE_URL + "/documents/local-rules-and-forms",
}
_PAGE_PARAM = "page"
_COUNTY_PARAM = "field_county_target_id"

_MAX_FILENAME_CHARS = 120
_FALLBACK_STEM = "form"

_PAGE_TIMEOUT_SECONDS = 20
_FILE_TIMEOUT_SECONDS = 30
_RETRIES = 3
_RETRY_DELAY_SECONDS = 1.0
_REQUEST_SPACING_SECONDS = 0.15
_FORBIDDEN = 403

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Referer": _BASE_URL + "/",
}

# County name -> Drupal taxonomy id (from the site's filter sidebar). Private:
# callers pass names from ``NC_COUNTIES``; the ids never leave this module.
_COUNTY_IDS: dict[str, str] = {
    "Alamance": "138", "Alexander": "139", "Alleghany": "140", "Anson": "141",
    "Ashe": "142", "Avery": "143", "Beaufort": "144", "Bertie": "145",
    "Bladen": "146", "Brunswick": "147", "Buncombe": "148", "Burke": "149",
    "Cabarrus": "150", "Caldwell": "151", "Camden": "152", "Carteret": "153",
    "Caswell": "154", "Catawba": "155", "Chatham": "156", "Cherokee": "157",
    "Chowan": "158", "Clay": "159", "Cleveland": "160", "Columbus": "161",
    "Craven": "162", "Cumberland": "163", "Currituck": "164", "Dare": "165",
    "Davidson": "166", "Davie": "167", "Duplin": "168", "Durham": "169",
    "Edgecombe": "170", "Forsyth": "171", "Franklin": "172", "Gaston": "173",
    "Gates": "174", "Graham": "175", "Granville": "176", "Greene": "177",
    "Guilford": "178", "Halifax": "179", "Harnett": "180", "Haywood": "181",
    "Henderson": "182", "Hertford": "183", "Hoke": "184", "Hyde": "185",
    "Iredell": "186", "Jackson": "187", "Johnston": "188", "Jones": "189",
    "Lee": "190", "Lenoir": "191", "Lincoln": "192", "Macon": "193",
    "Madison": "194", "Martin": "195", "McDowell": "196", "Mecklenburg": "197",
    "Mitchell": "198", "Montgomery": "199", "Moore": "200", "Nash": "201",
    "New Hanover": "202", "Northampton": "203", "Onslow": "204", "Orange": "205",
    "Pamlico": "206", "Pasquotank": "207", "Pender": "208", "Perquimans": "209",
    "Person": "210", "Pitt": "211", "Polk": "212", "Randolph": "213",
    "Richmond": "214", "Robeson": "215", "Rockingham": "216", "Rowan": "217",
    "Rutherford": "218", "Sampson": "219", "Scotland": "220", "Stanly": "221",
    "Stokes": "222", "Surry": "223", "Swain": "224", "Transylvania": "225",
    "Tyrrell": "226", "Union": "227", "Vance": "228", "Wake": "229",
    "Warren": "230", "Washington": "231", "Watauga": "232", "Wayne": "233",
    "Wilkes": "234", "Wilson": "235", "Yadkin": "236", "Yancey": "237",
}

# Listing page: one <article class="list__item"> per document, whose
# <h3 class="list__title"> holds the link to the detail page.
_LISTING_ITEM_RE = re.compile(r'<article[^>]+class="[^"]*\blist__item\b[^"]*"[^>]*>(.*?)</article>', re.DOTALL)
_LISTING_TITLE_RE = re.compile(
    r'<h3[^>]+class="[^"]*\blist__title\b[^"]*"[^>]*>.*?<a\s+[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL
)
_NEXT_PAGE_RE = re.compile(r'<li[^>]+class="[^"]*\bpagination__next\b[^"]*"[^>]*>\s*<a\s+[^>]*href="[^"]*page=(\d+)"')
_HTML_DOCUMENT_RE = re.compile(r"<(?:!doctype\s+html|html|body)\b", re.IGNORECASE)

# Detail page: the PDF link, in order of how often each shape appears.
_PDF_HREF_RE = re.compile(r'href="([^"]*\.pdf[^"]*)"', re.IGNORECASE)
_FILE_CLASS_HREF_RE = re.compile(r'class="[^"]*file[^"]*"[^>]*href="([^"]+)"', re.IGNORECASE)
_S3_LINK_RE = re.compile(r"(https?://[^\"']+s3fs-public[^\"']+)")
_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_UNSAFE_NAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f&]')


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tick(on_progress: ProgressCallback | None, phase: str, done: int, total: int, current: str = "") -> None:
    if on_progress:
        on_progress(Progress(phase, done, total, current))


# --------------------------------------------------------------------------- #
# Transport boundary (private: HTTP stays behind it)
# --------------------------------------------------------------------------- #


class _FetchError(Exception):
    """One URL could not be fetched (network failure or a non-200 status).
    The downloader decides what it means: a listing page => the run fails;
    a detail page or PDF => that document is ``failed``."""


class _FormsTransport(ABC):
    """What the downloader needs from the web: pages as text, files as bytes."""

    @abstractmethod
    def get_text(self, url: str) -> str:
        """The decoded body of an HTML page.

        Raises:
            _FetchError: The page could not be fetched.
        """

    @abstractmethod
    def get_bytes(self, url: str) -> bytes:
        """The raw body of a file.

        Raises:
            _FetchError: The file could not be fetched.
        """


class _RequestsTransport(_FormsTransport):
    """``requests`` with the original scraper's headers and retries, paced so
    consecutive requests are at least ``_REQUEST_SPACING_SECONDS`` apart.
    ``requests`` is imported on first use so the package stays importable
    without it."""

    def __init__(self) -> None:
        self._session: Any = None
        self._last_request = 0.0

    def get_text(self, url: str) -> str:
        return self._get(url, _PAGE_TIMEOUT_SECONDS).text

    def get_bytes(self, url: str) -> bytes:
        return self._get(url, _FILE_TIMEOUT_SECONDS).content

    def _get(self, url: str, timeout: int) -> Any:
        session = self._connect()
        last_error = ""
        for attempt in range(_RETRIES):
            self._pace()
            try:
                response = session.get(url, timeout=timeout)
            except Exception as exc:  # requests raises its own hierarchy; none may escape
                last_error = str(exc)
            else:
                if response.status_code == 200:
                    return response
                last_error = f"HTTP {response.status_code}"
                if not (response.status_code == _FORBIDDEN and attempt == 0):
                    break   # a definite answer; only a first 403 is worth one retry
            if attempt < _RETRIES - 1:
                time.sleep(_RETRY_DELAY_SECONDS)
        raise _FetchError(f"{url}: {last_error}")

    def _pace(self) -> None:
        wait = self._last_request + _REQUEST_SPACING_SECONDS - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _connect(self) -> Any:
        if self._session is None:
            import requests

            self._session = requests.Session()
            self._session.headers.update(_HEADERS)
        return self._session


# --------------------------------------------------------------------------- #
# Parsing helpers (ported; module-private)
# --------------------------------------------------------------------------- #


def _listing_url(listing: FormsListing, page: int, county_id: str) -> str:
    params: dict[str, str] = {}
    if page > 0:
        params[_PAGE_PARAM] = str(page)
    if county_id:
        params[_COUNTY_PARAM] = county_id
    url = _LISTING_URLS[listing]
    return url + "?" + urlencode(params) if params else url


def _clean_text(fragment: str) -> str:
    return _WHITESPACE_RE.sub(" ", html.unescape(_TAG_RE.sub("", fragment))).strip()


def _parse_listing_items(page_html: str, page_url: str) -> list[tuple[str, str]]:
    """``(title, absolute detail url)`` for every item on a listing page."""
    items: list[tuple[str, str]] = []
    for block in _LISTING_ITEM_RE.findall(page_html):
        match = _LISTING_TITLE_RE.search(block)
        if not match:
            continue
        href = html.unescape(match.group(1).strip())
        title = _clean_text(match.group(2))
        if href and title:
            items.append((title, urljoin(page_url, href)))
    return items


def _has_next_page(page_html: str, current_page: int) -> bool:
    if _NEXT_PAGE_RE.search(page_html):
        return True
    return f"{_PAGE_PARAM}={current_page + 1}" in page_html


def _looks_like_html(page_html: str) -> bool:
    return bool(_HTML_DOCUMENT_RE.search(page_html))


def _find_pdf_url(page_html: str, page_url: str) -> str:
    """The PDF a detail page links to, or ``""``. Prefers a ``.pdf`` link on
    nccourts.gov, then any ``.pdf`` link, then any file / s3fs-public link."""
    candidates: list[str] = []
    for pattern in (_PDF_HREF_RE, _FILE_CLASS_HREF_RE):
        for match in pattern.finditer(page_html):
            candidates.append(urljoin(page_url, html.unescape(match.group(1))))
    for match in _S3_LINK_RE.finditer(page_html):
        candidates.append(html.unescape(match.group(1)))
    for candidate in candidates:
        if ".pdf" in candidate.lower() and "nccourts.gov" in candidate.lower():
            return candidate
    for candidate in candidates:
        if ".pdf" in candidate.lower():
            return candidate
    for candidate in candidates:
        if candidate:
            return candidate
    return ""


def _title_to_filename(title: str) -> str:
    """The file a document is saved under: the title with filesystem-unsafe
    characters blanked, whitespace collapsed, trailing dots removed, at most
    120 characters, plus ``.pdf``."""
    safe = _UNSAFE_NAME_CHARS_RE.sub(" ", title)
    safe = _WHITESPACE_RE.sub(" ", safe).strip()[:_MAX_FILENAME_CHARS].rstrip(" .")
    if safe.lower().endswith(".pdf"):
        safe = safe[:-4].rstrip(" .")
    return (safe or _FALLBACK_STEM) + ".pdf"


# --------------------------------------------------------------------------- #
# The downloader
# --------------------------------------------------------------------------- #


class ProductionFormsDownloader(FormsDownloader):
    """Downloads AOC forms and county local rules from nccourts.gov.

    Args:
        authenticator: Validates every session before any other check.
        cases: Resolves the case (``CaseNotFoundError``).
        transport: The web. ``None`` means live HTTP to nccourts.gov.
    """

    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        transport: _FormsTransport | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._transport: _FormsTransport = transport if transport is not None else _RequestsTransport()

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def download(
        self,
        session: Session,
        case_id: int,
        listing: FormsListing,
        dest_folder: str,
        county: str = "",
        on_progress: ProgressCallback | None = None,
        stop: StopCheck | None = None,
    ) -> FormsDownloadReport:
        self._auth.current_user(session)
        self._cases.get_case(session, case_id)
        if county and county not in NC_COUNTIES:
            raise UnknownCountyError(county)
        dest = Path(dest_folder)
        if not dest.is_dir():
            raise RootNotFoundError(dest_folder)
        wanted = county if listing is FormsListing.LOCAL_RULES else ""
        started = _now()

        items = self._walk_listing(listing, _COUNTY_IDS[wanted] if wanted else "", on_progress, stop)

        downloaded = skipped = 0
        failed: list[str] = []
        if items:
            _tick(on_progress, FORMS_PHASE_DOCUMENT, 0, len(items))
        for index, (title, detail_url) in enumerate(items):
            _abort_if_stopped(stop)
            outcome = self._fetch_document(title, detail_url, dest)
            if outcome is None:
                failed.append(title)
            elif outcome:
                downloaded += 1
            else:
                skipped += 1
            _tick(on_progress, FORMS_PHASE_DOCUMENT, index + 1, len(items), title)

        return FormsDownloadReport(
            case_id=case_id,
            listing=listing,
            county=wanted,
            dest_folder=dest_folder,
            started_at=started,
            finished_at=_now(),
            listed=len(items),
            downloaded=downloaded,
            skipped=skipped,
            failed=tuple(failed),
        )

    # ------------------------------------------------------------------ #
    # Steps
    # ------------------------------------------------------------------ #

    def _walk_listing(
        self,
        listing: FormsListing,
        county_id: str,
        on_progress: ProgressCallback | None,
        stop: StopCheck | None,
    ) -> list[tuple[str, str]]:
        """Every ``(title, detail url)`` across all pages of the listing.

        Raises:
            FormsSiteError: A page could not be fetched or is not a listing.
            FormsAbortedError: ``stop()`` returned ``True``.
        """
        items: list[tuple[str, str]] = []
        page = 0
        while True:
            _abort_if_stopped(stop)
            url = _listing_url(listing, page, county_id)
            _tick(on_progress, FORMS_PHASE_LISTING, page, 0, url)
            try:
                page_html = self._transport.get_text(url)
            except _FetchError as exc:
                raise FormsSiteError(str(exc)) from exc
            if not _looks_like_html(page_html):
                raise FormsSiteError(url)
            page_items = _parse_listing_items(page_html, url)
            if not page_items:
                break   # page 0: an empty listing; later pages: ran off the end
            items.extend(page_items)
            if not _has_next_page(page_html, page):
                break
            page += 1
        return items

    def _fetch_document(self, title: str, detail_url: str, dest: Path) -> bool | None:
        """Save one document. ``True`` downloaded, ``False`` skipped (a file
        with that name already exists), ``None`` failed (no PDF on the detail
        page, or the page or PDF could not be fetched).

        Raises:
            StorageError: The PDF was fetched but could not be written.
        """
        target = dest / _title_to_filename(title)
        if target.exists():
            return False
        try:
            detail_html = self._transport.get_text(detail_url)
        except _FetchError:
            return None
        pdf_url = _find_pdf_url(detail_html, detail_url)
        if not pdf_url:
            return None
        try:
            payload = self._transport.get_bytes(pdf_url)
        except _FetchError:
            return None
        return _write_new_file(target, payload)


def _abort_if_stopped(stop: StopCheck | None) -> None:
    if stop and stop():
        raise FormsAbortedError()


def _write_new_file(target: Path, payload: bytes) -> bool:
    """Create ``target`` with ``payload``; ``False`` if it already exists
    (exclusive create, so nothing is ever overwritten).

    Raises:
        StorageError: The file could not be written. A partial file is removed.
    """
    try:
        with open(target, "xb") as handle:
            handle.write(payload)
    except FileExistsError:
        return False
    except OSError as exc:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise StorageError(str(exc)) from exc
    return True
