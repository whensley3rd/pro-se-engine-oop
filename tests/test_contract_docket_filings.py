"""Both implementations: originals, independent resume and typed partial reports."""
from pathlib import Path
import hashlib
import json

import pytest

from contracts import IncompleteCollectionError, SearchAbortedError, SearchMode, SearchParams
from src.testing.mocks import _simple_pdf


@pytest.fixture
def world(docket_services):
    auth, cases, searcher, portal = docket_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20CVD006144-590")
    search = searcher.save_search(session, case.id, "attorney", SearchParams(SearchMode.ATTORNEY, bar_number="1"))
    for number in ("20CVD006144-590", "21CVD000001-590"):
        portal.publish(number)
    return searcher, portal, session, case, search


def run(world, folder, **kwargs):
    searcher, _, session, case, search = world
    return searcher.print_dockets(session, case.id, search.id, str(folder), **kwargs)


def publish(world, identity="d1", filename="Complaint.pdf", case="20CVD006144-590", **kwargs):
    world[1].publish_document(case, identity, filename, _simple_pdf([identity]), **kwargs)


def test_attorney_multiple_cases_originals_manifest_and_independent_docket_resume(world, tmp_path):
    first = run(world, tmp_path)
    assert first.saved == 2
    publish(world)
    publish(world, "a1", case="21CVD000001-590")
    result = run(world, tmp_path)
    assert result.saved == 0 and result.already_present == 2
    assert (result.filings.discovered, result.filings.saved, result.filings.failed) == (2, 2, 0)
    assert result.filings.complete
    for doc in result.filings.documents:
        target = Path(doc.saved_path)
        assert target.parent.name == "Case Events" and target.parent.parent.name.startswith("Case No. ")
        assert target.read_bytes() == _simple_pdf([doc.document_id])
        assert hashlib.sha256(target.read_bytes()).hexdigest() == doc.sha256
        manifest = json.loads((target.parent.parent / ".prose-case-files.json").read_text())
        assert manifest["documents"][doc.document_id]["saved_filename"] == f"Case Events/{target.name}"
    second = run(world, tmp_path)
    assert second.filings.already_present == 2 and second.filings.saved == 0
    publish(world, "new")
    third = run(world, tmp_path)
    assert third.filings.already_present == 2 and third.filings.saved == 1


def test_duplicate_links_once_same_filename_distinct_ids_survive_and_user_files_unchanged(world, tmp_path):
    publish(world)
    publish(world)
    publish(world, "d2")
    result = run(world, tmp_path)
    assert result.filings.saved == 2
    assert len(set(d.saved_path for d in result.filings.documents)) == 2
    target = Path(result.filings.documents[0].saved_path)
    target.write_bytes(b"user replacement")
    retried = run(world, tmp_path)
    assert retried.filings.saved == 1 and retried.filings.already_present == 1
    assert target.read_bytes() == b"user replacement"
    assert retried.filings.documents[0].saved_path != str(target)


def test_failure_restricted_html_and_retry_do_not_count_as_saved(world, tmp_path):
    publish(world, "ok")
    publish(world, "expired")
    publish(world, "private", unavailable="restricted_by_portal")
    world[1].publish_document("20CVD006144-590", "login", "Fake.pdf", b"<html>Login</html>", content_type="application/pdf")
    world[1].document_failures.add("expired")
    first = run(world, tmp_path)
    assert (first.filings.discovered, first.filings.saved, first.filings.unavailable, first.filings.failed) == (4,1,1,2)
    assert not first.filings.complete
    world[1].document_failures.clear()
    again = run(world, tmp_path)
    assert (again.filings.saved, again.filings.already_present, again.filings.failed) == (1,1,1)
    assert len(list(tmp_path.rglob("*.part"))) == 0


def test_cancellation_keeps_completed_files_manifest_and_partial_report(world, tmp_path):
    publish(world, "one")
    publish(world, "two")
    count = 0
    def progress(p):
        nonlocal count
        if p.phase == "document":
            count += 1
    with pytest.raises(SearchAbortedError) as caught:
        run(world, tmp_path, on_progress=progress, stop=lambda: count >= 2)
    report = caught.value.print_result.filings
    assert report.saved == 1 and not report.complete
    assert Path(report.documents[0].saved_path).is_file()
    resumed = run(world, tmp_path)
    assert resumed.filings.saved == 1 and resumed.filings.already_present == 1


@pytest.mark.parametrize("failure", ["outer", "documents"])
def test_discovery_failure_preserves_partial_files_and_report(world, tmp_path, failure):
    publish(world)
    if failure == "outer":
        world[1].incomplete = ("Grid", 2, "navigation_timeout")
    else:
        world[1].discovery_failures.add("20CVD006144-590")
    with pytest.raises(IncompleteCollectionError) as caught:
        run(world, tmp_path)
    result = caught.value.print_result
    assert result.filings.saved == 1 and not result.filings.complete
    assert Path(result.filings.documents[0].saved_path).is_file()


def test_old_print_result_positional_constructor_remains_valid_and_reports_unattempted():
    from contracts import DocketPrintResult
    from datetime import datetime, timezone
    result = DocketPrintResult(1, "folder", 2, 0, datetime.now(timezone.utc))
    assert result.saved == 2 and result.filings.discovered == 0
    assert not result.filings.complete and result.failures == ()


def test_zero_document_cases_write_completed_discovery_ledger(world, tmp_path):
    result = run(world, tmp_path)
    assert result.filings.complete and result.filings.discovered == 0
    ledgers = list(tmp_path.glob('Case No. */.prose-case-files.json'))
    assert len(ledgers) == 2
    for path in ledgers:
        data = json.loads(path.read_text())
        assert data['documents'] == {}
        assert data['discovery']['status'] == 'complete'
        assert data['discovery']['started_at'] and data['discovery']['finished_at']


def test_discovery_failure_before_first_document_is_durable(world, tmp_path):
    world[1].discovery_failures.add('20CVD006144-590')
    with pytest.raises(IncompleteCollectionError):
        run(world, tmp_path)
    ledger = tmp_path / 'Case No. 20CVD006144-590/.prose-case-files.json'
    data = json.loads(ledger.read_text())
    assert data['documents'] == {}
    assert data['discovery']['status'] == 'incomplete'
    assert data['discovery']['issues'][0]['reason'] == 'navigation_timeout'


def test_cancel_before_first_filing_is_durable_in_ledger(world, tmp_path):
    publish(world, 'one')
    cancel = False
    def progress(p):
        nonlocal cancel
        if p.phase == 'document':
            cancel = True
    with pytest.raises(SearchAbortedError) as caught:
        run(world, tmp_path, on_progress=progress, stop=lambda: cancel)
    assert caught.value.print_result.filings.saved == 0
    ledger = tmp_path / 'Case No. 20CVD006144-590/.prose-case-files.json'
    assert json.loads(ledger.read_text())['discovery']['status'] == 'cancelled'
    assert not list(ledger.parent.glob('Case Events/*.pdf'))


def test_original_engine_layout_and_case_file_index(world, tmp_path):
    """Case No. <case>/Docket and /Case Events, plus the original Case File Index.csv."""
    import csv
    publish(world)
    result = run(world, tmp_path)
    dockets = sorted(tmp_path.glob("Case No. */Docket/* Case No. * Docket.pdf"))
    assert [p.parent.parent.name for p in dockets] == ["Case No. 20CVD006144-590", "Case No. 21CVD000001-590"]
    (doc,) = result.filings.documents
    with (tmp_path / "Case File Index.csv").open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    assert list(rows[0]) == ["CaseNumber", "County", "Caption", "Category", "EventDate", "EventIndex",
                             "Description", "CreatedDateTime", "JudicialOfficer", "FilingParty",
                             "DownloadedDateTime", "SourceUrl", "LocalPath", "SHA256"]
    assert sorted(r["Category"] for r in rows) == ["Case Event", "Docket", "Docket"]
    (event,) = [r for r in rows if r["Category"] == "Case Event"]
    assert (event["CaseNumber"], Path(event["LocalPath"]), event["SHA256"]) == (
        "20CVD006144-590", Path(doc.saved_path), doc.sha256)
    run(world, tmp_path)  # nothing new saved, nothing new cataloged
    with (tmp_path / "Case File Index.csv").open(encoding="utf-8-sig", newline="") as source:
        assert len(list(csv.DictReader(source))) == 3
