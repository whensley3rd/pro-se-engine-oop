"""A case's documents from the portal's JSON service. Synthetic JSON shaped like the live
CaseEvents answer (checked 2026-10-19 on Bannon 26CV026858-910 and Lee 26CV000427-800)."""
import pytest

from contracts import PortalError
from src.features import _docket_api as api
from src.features.docket import _PlaywrightPortal, _ResultRow

BASE = "https://portal-nc.tylertech.cloud/Portal"
ORIGIN = "https://portal-nc.tylertech.cloud"


def doc(doc_id, name, version_id="V", fragment="F", current=True, not_public=0):
    return {"DocumentID": doc_id, "DocumentName": name, "NotForPublicViewFlag": not_public,
            "CurrentDocumentVersionID": doc_id * 10, "DocumentTypeID": {"CodeID": "1418", "Description": "Public"},
            "ParentLinks": [{"ParentTypeID": "2", "ParentID": 9, "NodeID": 8},
                            {"ParentTypeID": "1", "ParentID": 36294484, "NodeID": 101092001}],
            "DocumentVersion": {"DocumentVersionID": 1, "IsCurrentVersion": False, "EncryptedDocumentVersionID": "OLD" + version_id},
            "DocumentVersions": [{"DocumentVersionID": doc_id * 10, "IsCurrentVersion": current,
                                  "EncryptedDocumentVersionID": "ENCV" + version_id,
                                  "DocumentFragments": [{"EncryptedDocumentFragmentID": "ENCF" + fragment}]}]}


def event(event_id, index, date, kind, comment, documents, parties=(), judge=None, stamp="10/15/2026 13:48:08:877"):
    return {"SortEventDate": date, "DocumentNotForPublicViewFlag": False,
            "Event": {"EventId": event_id, "DocumentIndex": index, "TypeId": {"Description": kind}, "Comment": comment,
                      "TimestampCreate": stamp, "JudgeId": judge, "Documents": documents,
                      "Partys": [{"ActKey": k, "ConnectionType": t, "FormattedName": n} for k, t, n in parties]}}


EVENTS = [
    event(11, 3, "10/15/2026", "Order", "On Motion for Remote Hearing", [doc(101, "Order.pdf", "A", "A")],
          parties=[("I", "Attorney", "BANNON, CARMEN"), ("F", "Plaintiff", "Miller, Karl "), ("F", "Plaintiff", "Doe, Jane")],
          judge={"Description": "RIDGEWAY, PAUL C"}),
    event(12, 2, "10/08/2026", "Subpoena", None, [doc(102, "Subpoena", "B", "B"), doc(103, "Subpoena", "C", "C")],
          stamp="10/09/2026 08:41:30:697"),
    event(13, 1, "07/17/2026", "Motion", "Motion to Vacate", [doc(104, "m.pdf", "D", "D", not_public=1)]),
]


def test_case_key_is_the_id_in_the_search_row_address():
    assert api.case_key(ORIGIN + "/app/RegisterOfActions/?id=ABC123") == "ABC123"
    with pytest.raises(PortalError, match="case_key_missing"):
        api.case_key(ORIGIN + "/app/RegisterOfActions/")


def test_created_is_printed_the_way_the_page_prints_it():
    assert api._created("10/15/2026 13:48:08:877") == "10/15/2026 1:48 PM"
    assert api._created("10/09/2026 08:41:30:697") == "10/09/2026 8:41 AM"
    assert api._created("10/09/2026 00:05:00:000") == "10/09/2026 12:05 AM"
    assert api._created("") == ""


def test_every_document_of_every_event_is_listed_including_events_with_two():
    docs = api.documents_from_events(EVENTS, "C1", BASE)
    assert len(docs) == 4 and len({d.identity for d in docs}) == 4  # the two siblings are told apart
    assert [d.event_index for d in docs] == ["3", "2", "2", "1"]


def test_documents_that_do_not_collide_keep_the_identity_the_page_scraper_saved():
    alone = [EVENTS[0], EVENTS[2]]
    assert [d.identity for d in api.documents_from_events(alone, "C1", BASE)] ==            [d.identity for d in api._documents_from_events(alone, "C1", BASE)]
    both = api.documents_from_events(EVENTS, "C1", BASE)
    assert both[0].identity == api._documents_from_events(EVENTS, "C1", BASE)[0].identity  # the first event is untouched


def test_catalog_fields_are_built_as_the_page_scraper_saved_them():
    docs = api.documents_from_events(EVENTS, "C1", BASE)
    first = docs[0]
    assert first.title == "2026-10-15 Order - On Motion for Remote Hearing"
    assert (first.event_date, first.created, first.officer) == ("10/15/2026", "10/15/2026 1:48 PM", "RIDGEWAY, PAUL C")
    assert first.filed_by == "Plaintiff Miller, Karl; Plaintiff Doe, Jane"  # the F parties only
    assert docs[3].title == "2026-07-17 Motion to Vacate" and docs[3].unavailable == "restricted_by_portal"


def test_identity_uses_only_stable_id_fields_never_encrypted_ones():
    document = EVENTS[0]["Event"]["Documents"][0]
    found = api._ids({"event": EVENTS[0], "doc": document, "version": document["DocumentVersions"][0]})
    assert found["doc.DocumentID"] == 101 and found["event.Event.EventId"] == 11
    assert not any("ENC" in str(value) for value in found.values())
    first, again = api.documents_from_events(EVENTS, "C1", BASE)[0], api.documents_from_events(EVENTS, "C1", BASE)[0]
    assert first.identity == again.identity and first.identity.startswith("portal:")


def test_viewer_address_uses_the_fragment_id_for_the_current_version_else_the_version_id():
    current = api.documents_from_events(EVENTS, "C1", BASE)[0]
    assert "documentID=ENCFA" in current.viewer_url and "isVersionId=false" in current.viewer_url
    assert "caseNum=C1" in current.viewer_url and "locationId=101092001" in current.viewer_url and "caseId=36294484" in current.viewer_url
    old = [event(11, 3, "10/15/2026", "Order", "x", [doc(101, "Order.pdf", "A", "A", current=False)])]
    older = api.documents_from_events(old, "C1", BASE)[0]  # no current version: the portal's other version, flagged as a version id
    assert "documentID=OLDA" in older.viewer_url and "isVersionId=true" in older.viewer_url


class FakeSession:
    def __init__(self, pages):
        self.pages, self.urls = pages, []

    def get(self, url, timeout=0):
        self.urls.append(url)
        data = self.pages.pop(0)
        return type("R", (), {"status_code": data.get("status", 200), "json": lambda s: data["json"]})()


def test_events_are_fetched_in_pages_until_the_portal_count_is_reached(monkeypatch):
    monkeypatch.setattr(api, "_PAGE", 2)
    session = FakeSession([{"json": {"Count": 3, "Events": EVENTS[:2]}}, {"json": {"Count": 3, "Events": EVENTS[2:]}}])
    assert len(api.fetch_case_events(session, ORIGIN, "KEY")) == 3
    assert "skip=0" in session.urls[0] and "skip=2" in session.urls[1] and "CaseEvents('KEY')" in session.urls[0]


def test_a_bot_check_answer_or_a_short_count_is_an_error_not_a_partial_case():
    with pytest.raises(PortalError, match="case_json_http_202"):
        api.fetch_case_events(FakeSession([{"status": 202, "json": {}}]), ORIGIN, "K")
    with pytest.raises(PortalError, match="case_events_count_mismatch"):
        api.fetch_case_events(FakeSession([{"json": {"Count": 5, "Events": EVENTS}}, {"json": {"Count": 5, "Events": []}}]), ORIGIN, "K")


def test_hearings_are_detected_so_the_page_reads_those_cases():
    assert api.has_hearings(FakeSession([{"json": {"Count": 0, "Hearings": [], "MinutesEvents": []}}]), ORIGIN, "K") is False
    assert api.has_hearings(FakeSession([{"json": {"Count": 2, "Hearings": [1, 2]}}]), ORIGIN, "K") is True


def _portal(session, rows=True):
    portal = _PlaywrightPortal("unused", delay_range=(0, 0))
    portal._rows = {"C1": _ResultRow("C1", ORIGIN + "/app/RegisterOfActions/?id=KEY")} if rows else {}
    portal.refresh_http = lambda: None
    portal._http = session
    return portal


def test_the_portal_lists_documents_from_json_and_falls_back_to_the_page_on_any_surprise():
    ok = FakeSession([{"json": {"Count": 0, "Hearings": []}}, {"json": {"Count": 3, "Events": EVENTS}}])
    assert len(_portal(ok)._api_documents("C1")) == 4
    assert _portal(FakeSession([]), rows=False)._api_documents("C1") is None  # no search row for the case
    assert _portal(FakeSession([{"status": 202, "json": {}}]))._api_documents("C1") is None  # bot check
    assert _portal(FakeSession([{"json": {"Count": 1, "Hearings": [1]}}]))._api_documents("C1") is None  # hearings: the page reads them
