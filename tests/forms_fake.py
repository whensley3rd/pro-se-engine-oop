"""Fake nccourts.gov for the ``FormsDownloader`` contract tests.

Not a test module: no ``test_`` prefix, so pytest does not collect it.

``FakeFormsSite`` is both the *controller* the tests drive (``publish``,
``online``) and the *transport* ``ProductionFormsDownloader`` is wired to. It
answers URLs the way the real Drupal site does, in miniature: a listing page
holds ``<article class="list__item">`` blocks with ``<h3 class="list__title">``
links, honours ``?page=N`` and ``?field_county_target_id=<id>``, and shows a
``pagination__next`` link while more pages remain; a detail page links to the
PDF (or, for a ``broken`` item, to nothing); the PDF URL serves the bytes. So
the downloader's pagination, parsing, PDF discovery, naming and skip-existing
all run for real in the contract tests, and only the wire stays fake.

Knobs for production-specific tests: ``page_size`` (items per listing page),
``fail_pdf`` (titles whose PDF URL answers with an error) and ``requests``
(every URL fetched, in order).
"""

from __future__ import annotations

import dataclasses
from urllib.parse import parse_qs, urlsplit

from contracts import FormsListing
from src.features.forms import _COUNTY_IDS, _LISTING_URLS, _FetchError, _FormsTransport

_COUNTY_BY_ID = {county_id: county for county, county_id in _COUNTY_IDS.items()}


@dataclasses.dataclass(frozen=True)
class _Item:
    listing: FormsListing
    title: str
    pdf: bytes
    county: str
    broken: bool
    slug: str


def _slug(index: int, title: str) -> str:
    stem = "".join(ch.lower() if ch.isalnum() else "-" for ch in title).strip("-") or "item"
    return f"{index}-{stem}"


class FakeFormsSite(_FormsTransport):
    def __init__(self, page_size: int = 2) -> None:
        self.online = True
        self.page_size = page_size
        self.fail_pdf: set[str] = set()
        self.requests: list[str] = []
        self._items: list[_Item] = []

    # ------------------------------------------------------------------ #
    # Controller surface (tests)
    # ------------------------------------------------------------------ #

    def publish(
        self,
        listing: FormsListing,
        title: str,
        *,
        pdf: bytes = b"%PDF-1.4\n%%EOF\n",
        county: str = "",
        broken: bool = False,
    ) -> None:
        self._items.append(_Item(listing, title, pdf, county, broken, _slug(len(self._items), title)))

    # ------------------------------------------------------------------ #
    # Transport surface (the downloader)
    # ------------------------------------------------------------------ #

    def get_text(self, url: str) -> str:
        self.requests.append(url)
        if not self.online:
            raise _FetchError(f"{url}: connection refused")
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}{parts.path}"
        for listing, listing_url in _LISTING_URLS.items():
            if base == listing_url:
                return self._listing_page(listing, parse_qs(parts.query))
            if base.startswith(listing_url + "/"):
                return self._detail_page(base[len(listing_url) + 1 :])
        raise _FetchError(f"{url}: HTTP 404")

    def get_bytes(self, url: str) -> bytes:
        self.requests.append(url)
        if not self.online:
            raise _FetchError(f"{url}: connection refused")
        for item in self._items:
            if url == self._pdf_url(item):
                if item.title in self.fail_pdf:
                    raise _FetchError(f"{url}: HTTP 500")
                return item.pdf
        raise _FetchError(f"{url}: HTTP 404")

    # ------------------------------------------------------------------ #
    # Pages
    # ------------------------------------------------------------------ #

    def _listing_page(self, listing: FormsListing, query: dict[str, list[str]]) -> str:
        page = int(query.get("page", ["0"])[0])
        county = ""
        if "field_county_target_id" in query:
            county = _COUNTY_BY_ID.get(query["field_county_target_id"][0], "")
            if not county:
                raise _FetchError("unknown county id")
        matching = [i for i in self._items if i.listing is listing and (not county or i.county == county)]
        shown = matching[page * self.page_size : (page + 1) * self.page_size]
        articles = "\n".join(
            f'<article class="list__item" about="/{item.slug}">\n'
            f'  <h3 class="list__title"><a href="{self._detail_path(item)}">{_escape(item.title)}</a></h3>\n'
            f"</article>"
            for item in shown
        )
        pager = ""
        if (page + 1) * self.page_size < len(matching):
            pager = f'<ul class="pagination"><li class="pagination__next"><a href="?page={page + 1}">Next</a></li></ul>'
        return (
            "<!DOCTYPE html><html><body>\n"
            f"<h1>{len(matching)} Documents</h1>\n"
            f'<div class="view-content">\n{articles}\n</div>\n{pager}\n'
            "</body></html>"
        )

    def _detail_page(self, slug: str) -> str:
        for item in self._items:
            if item.slug == slug:
                link = "" if item.broken else f'<a class="file--mime-application-pdf" href="{self._pdf_url(item)}">Download</a>'
                return f"<!DOCTYPE html><html><body><h1>{_escape(item.title)}</h1>\n{link}\n</body></html>"
        raise _FetchError(f"{slug}: HTTP 404")

    @staticmethod
    def _detail_path(item: _Item) -> str:
        return f"/documents/{'forms' if item.listing is FormsListing.AOC_FORMS else 'local-rules-and-forms'}/{item.slug}"

    @staticmethod
    def _pdf_url(item: _Item) -> str:
        return f"https://www.nccourts.gov/assets/documents/forms/{item.slug}.pdf"


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
