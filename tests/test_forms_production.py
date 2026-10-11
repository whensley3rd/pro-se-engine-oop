"""Unit tests for the parts of ``src/features/forms.py`` the contract tests
reach only indirectly: the HTML parsers on realistic nccourts.gov snippets,
the title-to-filename rule, the private county table, and the download
failure modes the fake site can stage (a PDF that will not download, a stop
mid-run, a request-level trace of what was fetched)."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracts import NC_COUNTIES, FormsAbortedError, FormsListing, FormsSiteError, StorageError
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionFormsDownloader
from src.features.forms import (
    _COUNTY_IDS,
    _find_pdf_url,
    _has_next_page,
    _listing_url,
    _parse_listing_items,
    _title_to_filename,
)
from tests.forms_fake import FakeFormsSite

LISTING_URL = "https://www.nccourts.gov/documents/forms"

LISTING_HTML = """
<!DOCTYPE html><html><body>
<div class="view-header">1,247 Forms</div>
<article class="list__item node--type-document" about="/documents/forms/civil-summons">
  <div class="list__content">
    <h3 class="list__title">
      <a href="/documents/forms/civil-summons" hreflang="en">Civil   Summons
        AOC-CV-100</a>
    </h3>
    <p>Form number AOC-CV-100 &amp; instructions</p>
  </div>
</article>
<article class="list__item" about="/documents/forms/complaint">
  <h3 class="list__title"><a href="https://www.nccourts.gov/documents/forms/complaint">Complaint &amp; Motion</a></h3>
</article>
<article class="list__item"><p>no title link here</p></article>
<nav class="pagination"><ul>
  <li class="pagination__item is-active"><a href="?page=0">1</a></li>
  <li class="pagination__next"><a href="?page=1" rel="next">Next</a></li>
</ul></nav>
</body></html>
"""

LAST_PAGE_HTML = """
<html><body>
<article class="list__item"><h3 class="list__title"><a href="/documents/forms/x">X</a></h3></article>
<nav class="pagination"><ul><li class="pagination__item"><a href="?page=3">4</a></li></ul></nav>
</body></html>
"""


# --------------------------------------------------------------------------- #
# Parsers
# --------------------------------------------------------------------------- #


def test_parse_listing_items_resolves_links_and_cleans_titles():
    items = _parse_listing_items(LISTING_HTML, LISTING_URL)
    assert items == [
        ("Civil Summons AOC-CV-100", "https://www.nccourts.gov/documents/forms/civil-summons"),
        ("Complaint & Motion", "https://www.nccourts.gov/documents/forms/complaint"),
    ]


def test_has_next_page_from_next_link_or_later_page_number():
    assert _has_next_page(LISTING_HTML, 0)
    assert not _has_next_page(LAST_PAGE_HTML, 3)
    assert _has_next_page(LAST_PAGE_HTML, 2)   # a link to page=3 while on page 2
    assert not _has_next_page("<html><body></body></html>", 0)


def test_listing_urls_carry_page_and_county_filter():
    assert _listing_url(FormsListing.AOC_FORMS, 0, "") == "https://www.nccourts.gov/documents/forms"
    assert _listing_url(FormsListing.AOC_FORMS, 2, "") == "https://www.nccourts.gov/documents/forms?page=2"
    assert (
        _listing_url(FormsListing.LOCAL_RULES, 0, "197")
        == "https://www.nccourts.gov/documents/local-rules-and-forms?field_county_target_id=197"
    )
    assert (
        _listing_url(FormsListing.LOCAL_RULES, 1, "197")
        == "https://www.nccourts.gov/documents/local-rules-and-forms?page=1&field_county_target_id=197"
    )


def test_find_pdf_url_prefers_nccourts_pdf_then_any_pdf_then_any_file_link():
    page = "https://www.nccourts.gov/documents/forms/civil-summons"
    nccourts = '<a href="/assets/documents/forms/cv100.pdf?VersionId=abc">Download</a>'
    other = '<a href="https://cdn.example.org/mirror/cv100.PDF">Mirror</a>'
    file_link = '<a class="file file--mime-application-pdf" href="/sites/default/files/cv100">File</a>'
    s3 = "<script>var u = 'https://files.nccourts.gov/s3fs-public/cv100';</script>"
    assert _find_pdf_url(other + nccourts, page) == "https://www.nccourts.gov/assets/documents/forms/cv100.pdf?VersionId=abc"
    assert _find_pdf_url(file_link + other, page) == "https://cdn.example.org/mirror/cv100.PDF"
    assert _find_pdf_url(file_link, page) == "https://www.nccourts.gov/sites/default/files/cv100"
    assert _find_pdf_url(s3, page) == "https://files.nccourts.gov/s3fs-public/cv100"
    assert _find_pdf_url('<a href="/a.pdf&amp;x=1">a</a>', page) == "https://www.nccourts.gov/a.pdf&x=1"
    assert _find_pdf_url("<html><body>nothing here</body></html>", page) == ""


def test_title_to_filename_is_safe_and_bounded():
    assert _title_to_filename("Civil Summons AOC-CV-100") == "Civil Summons AOC-CV-100.pdf"
    assert _title_to_filename('Motion: "To Dismiss" <draft> a/b\\c|d?e*f & g') == "Motion To Dismiss draft a b c d e f g.pdf"
    assert _title_to_filename("  Already   a file.PDF ") == "Already a file.pdf"
    assert _title_to_filename("Rules...") == "Rules.pdf"
    assert _title_to_filename("???") == "form.pdf"
    assert _title_to_filename("x" * 300) == "x" * 120 + ".pdf"


def test_county_table_names_every_nc_county_once():
    assert set(_COUNTY_IDS) == set(NC_COUNTIES)
    ids = list(_COUNTY_IDS.values())
    assert len(set(ids)) == 100 and all(i.isdigit() for i in ids)


# --------------------------------------------------------------------------- #
# Download failure modes through the fake site
# --------------------------------------------------------------------------- #


@pytest.fixture
def ready(tmp_path: Path):
    db = tmp_path / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)
    cases = ProductionCaseRegistry(db, auth)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    site = FakeFormsSite(page_size=1)
    dest = tmp_path / "Forms"
    dest.mkdir()
    return ProductionFormsDownloader(auth, cases, transport=site), site, session, case, dest


def test_pdf_that_fails_to_download_is_failed_and_the_rest_proceed(ready):
    downloader, site, session, case, dest = ready
    site.publish(FormsListing.AOC_FORMS, "Good Form", pdf=b"%PDF-1.4 good")
    site.publish(FormsListing.AOC_FORMS, "Bad Form", pdf=b"%PDF-1.4 bad")
    site.publish(FormsListing.AOC_FORMS, "Another Good Form", pdf=b"%PDF-1.4 good2")
    site.fail_pdf.add("Bad Form")
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert (report.listed, report.downloaded, report.skipped, report.failed) == (3, 2, 0, ("Bad Form",))
    assert sorted(p.name for p in dest.iterdir()) == ["Another Good Form.pdf", "Good Form.pdf"]


def test_every_listing_page_is_walked_before_any_document(ready):
    downloader, site, session, case, dest = ready
    for n in range(3):
        site.publish(FormsListing.AOC_FORMS, f"Form {n}")
    downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    listing_pages = [u for u in site.requests if u.startswith("https://www.nccourts.gov/documents/forms?") or u == LISTING_URL]
    assert listing_pages == [LISTING_URL, LISTING_URL + "?page=1", LISTING_URL + "?page=2"]
    assert site.requests[:3] == listing_pages   # all pages first, then detail pages and PDFs


def test_skipped_items_cost_no_requests(ready):
    downloader, site, session, case, dest = ready
    site.publish(FormsListing.AOC_FORMS, "Form A")
    (dest / "Form A.pdf").write_bytes(b"mine")
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert (report.skipped, report.downloaded) == (1, 0)
    assert site.requests == [LISTING_URL]
    assert (dest / "Form A.pdf").read_bytes() == b"mine"


def test_two_items_with_the_same_title_save_once(ready):
    downloader, site, session, case, dest = ready
    site.publish(FormsListing.AOC_FORMS, "Same Title", pdf=b"first")
    site.publish(FormsListing.AOC_FORMS, "Same Title", pdf=b"second")
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert (report.listed, report.downloaded, report.skipped) == (2, 1, 1)
    assert (dest / "Same Title.pdf").read_bytes() == b"first"


def test_stop_between_documents_keeps_what_was_saved(ready):
    downloader, site, session, case, dest = ready
    site.publish(FormsListing.AOC_FORMS, "Form A")
    site.publish(FormsListing.AOC_FORMS, "Form B")
    calls = iter([False, False, False, True, True])   # three listing checks pass, then stop
    with pytest.raises(FormsAbortedError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest), stop=lambda: next(calls))
    assert [p.name for p in dest.iterdir()] == ["Form A.pdf"]


def test_non_html_listing_is_a_site_error(ready):
    downloader, site, session, case, dest = ready
    site.get_text = lambda url: "Service temporarily unavailable"   # type: ignore[method-assign]
    with pytest.raises(FormsSiteError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))


def test_unwritable_destination_is_a_storage_error(ready, monkeypatch: pytest.MonkeyPatch):
    downloader, site, session, case, dest = ready
    site.publish(FormsListing.AOC_FORMS, "Form A")
    real_open = open

    def failing_open(file, mode="r", *args, **kwargs):
        if str(file).endswith("Form A.pdf") and "x" in mode:
            raise PermissionError("read-only folder")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr("builtins.open", failing_open)
    with pytest.raises(StorageError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert not (dest / "Form A.pdf").exists()
