"""Contract tests for ``FormsDownloader``.

Driven through the ``site`` controller the builder returns (see
``conftest.py``); the production class must be wired to a fake transport
standing in for nccourts.gov.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from contracts import (
    NC_COUNTIES,
    AppError,
    CaseNotFoundError,
    FormsAbortedError,
    FormsDownloadReport,
    FormsError,
    FormsListing,
    FormsSiteError,
    Progress,
    RootNotFoundError,
    Session,
    SessionExpiredError,
    UnknownCountyError,
)

PDF_A = b"%PDF-1.4\n% form A\n%%EOF\n"
PDF_B = b"%PDF-1.4\n% form B\n%%EOF\n"


@pytest.fixture
def logged_in(forms_services, tmp_path: Path):
    auth, cases, downloader, site = forms_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    dest = tmp_path / "Forms"
    dest.mkdir()
    return auth, downloader, site, session, case, dest


@pytest.fixture
def published(logged_in):
    auth, downloader, site, session, case, dest = logged_in
    site.publish(FormsListing.AOC_FORMS, "Civil Summons AOC-CV-100", pdf=PDF_A)
    site.publish(FormsListing.AOC_FORMS, "Complaint for Absolute Divorce", pdf=PDF_B)
    site.publish(FormsListing.LOCAL_RULES, "Mecklenburg Family Court Rules", pdf=PDF_A, county="Mecklenburg")
    site.publish(FormsListing.LOCAL_RULES, "Wake Civil Superior Rules", pdf=PDF_B, county="Wake")
    return downloader, site, session, case, dest


def _pdfs(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (FormsError, UnknownCountyError, FormsSiteError, FormsAbortedError):
        assert issubclass(exc, AppError)
    assert UnknownCountyError("Narnia").county == "Narnia"


def test_county_list_is_the_hundred_nc_counties():
    assert len(NC_COUNTIES) == 100 and len(set(NC_COUNTIES)) == 100
    assert {"Mecklenburg", "Wake", "New Hanover"} <= set(NC_COUNTIES)
    assert list(NC_COUNTIES) == sorted(NC_COUNTIES)


def test_report_is_frozen():
    fields = {f.name for f in dataclasses.fields(FormsDownloadReport)}
    assert {"listing", "county", "dest_folder", "listed", "downloaded", "skipped", "failed"} <= fields
    assert [m.value for m in FormsListing] == ["aoc_forms", "local_rules"]


# --------------------------------------------------------------------------- #
# download
# --------------------------------------------------------------------------- #


def test_download_saves_one_pdf_per_listed_item(published):
    downloader, _, session, case, dest = published
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert isinstance(report, FormsDownloadReport)
    assert (report.case_id, report.listing, report.county, report.dest_folder) == (case.id, FormsListing.AOC_FORMS, "", str(dest))
    assert (report.listed, report.downloaded, report.skipped, report.failed) == (2, 2, 0, ())
    assert report.started_at.tzinfo is not None and report.finished_at.tzinfo is not None
    saved = _pdfs(dest)
    assert len(saved) == 2 and all(name.lower().endswith(".pdf") for name in saved)
    assert sorted(saved.values()) == sorted([PDF_A, PDF_B])


def test_rerun_skips_and_never_overwrites(published):
    downloader, _, session, case, dest = published
    downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    before = _pdfs(dest)
    name = next(iter(before))
    (dest / name).write_bytes(b"edited by the user")
    again = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert (again.listed, again.downloaded, again.skipped, again.failed) == (2, 0, 2, ())
    assert (dest / name).read_bytes() == b"edited by the user"
    assert set(_pdfs(dest)) == set(before)


def test_local_rules_filtered_by_county(published):
    downloader, _, session, case, dest = published
    report = downloader.download(session, case.id, FormsListing.LOCAL_RULES, str(dest), county="Mecklenburg")
    assert (report.county, report.listed, report.downloaded) == ("Mecklenburg", 1, 1)
    assert list(_pdfs(dest).values()) == [PDF_A]


def test_local_rules_without_county_fetches_every_county(published):
    downloader, _, session, case, dest = published
    report = downloader.download(session, case.id, FormsListing.LOCAL_RULES, str(dest))
    assert (report.county, report.listed, report.downloaded) == ("", 2, 2)


def test_unknown_county_rejected_before_anything_is_fetched(published):
    downloader, _, session, case, dest = published
    with pytest.raises(UnknownCountyError):
        downloader.download(session, case.id, FormsListing.LOCAL_RULES, str(dest), county="Narnia")
    with pytest.raises(UnknownCountyError):
        downloader.download(session, case.id, FormsListing.LOCAL_RULES, str(dest), county="mecklenburg")
    with pytest.raises(UnknownCountyError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest), county="Narnia")
    assert _pdfs(dest) == {}


def test_aoc_forms_accept_and_ignore_a_valid_county(published):
    downloader, _, session, case, dest = published
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest), county="Wake")
    assert (report.county, report.listed, report.downloaded) == ("", 2, 2)


def test_empty_listing_downloads_nothing(logged_in):
    _, downloader, _, session, case, dest = logged_in
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert (report.listed, report.downloaded, report.skipped, report.failed) == (0, 0, 0, ())
    assert _pdfs(dest) == {}


def test_broken_item_is_reported_and_the_rest_proceed(published):
    downloader, site, session, case, dest = published
    site.publish(FormsListing.AOC_FORMS, "Form With No PDF", broken=True)
    report = downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert (report.listed, report.downloaded, report.skipped) == (3, 2, 0)
    assert report.failed == ("Form With No PDF",)
    assert len(_pdfs(dest)) == 2


def test_unreachable_site_fails_the_run(published):
    downloader, site, session, case, dest = published
    site.online = False
    with pytest.raises(FormsSiteError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest))
    assert _pdfs(dest) == {}


def test_missing_dest_folder_rejected(published, tmp_path: Path):
    downloader, _, session, case, _ = published
    with pytest.raises(RootNotFoundError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(tmp_path / "missing"))
    assert not (tmp_path / "missing").exists()


def test_stop_aborts(published):
    downloader, _, session, case, dest = published
    with pytest.raises(FormsAbortedError):
        downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest), stop=lambda: True)


def test_progress_is_reported(published):
    downloader, _, session, case, dest = published
    ticks: list[Progress] = []
    downloader.download(session, case.id, FormsListing.AOC_FORMS, str(dest), on_progress=ticks.append)
    assert ticks and {t.phase for t in ticks} <= {"listing", "document"}
    documents = [t for t in ticks if t.phase == "document"]
    assert documents and all(t.total == 2 for t in documents)


def test_unknown_case_rejected(published):
    downloader, _, session, _, dest = published
    with pytest.raises(CaseNotFoundError):
        downloader.download(session, 999, FormsListing.AOC_FORMS, str(dest))
    assert _pdfs(dest) == {}


def test_unknown_session_rejected(published):
    downloader, _, session, case, dest = published
    forged = Session(token="not-a-real-token", user=session.user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        downloader.download(forged, case.id, FormsListing.AOC_FORMS, str(dest))
    assert _pdfs(dest) == {}
