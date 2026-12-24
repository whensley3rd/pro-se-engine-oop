"""Unit tests for the parts of ``src/features/mail.py`` the contract tests
cannot reach through the fake transport: the Gmail wire format (query
rendering, payload parsing, date headers) and the importer's per-message
failure isolation."""

from __future__ import annotations

import base64
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from contracts import Direction, MailQuery, MailTransportError
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionMailImporter
from src.features.mail import (
    _case_no_variants,
    _head_from_resource,
    _message_from_resource,
    _parse_date,
    _render_query,
    _terms,
    _unique_name,
)
from tests.mail_helpers import FakeMailbox


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


# --------------------------------------------------------------------------- #
# Case-number variants and query rendering
# --------------------------------------------------------------------------- #


def test_case_no_variants_cover_every_rendering():
    variants = _case_no_variants("20-CVD-6144")
    assert variants[0] == "20CVD006144"
    assert {"20-CVD-006144", "20 CVD 006144", "20CVD6144", "20-CVD-6144", "20 CVD 6144"} <= set(variants)
    with_county = _case_no_variants("20 cvd 006144-590")
    assert with_county[0] == "20CVD006144-590" and "20CVD006144" in with_county
    assert _case_no_variants("hearing notice") == ("hearing notice",)
    assert _case_no_variants("   ") == ()


def test_terms_resolve_query():
    terms = _terms(MailQuery(case_number="20-CVD-6144", keywords=(" motion ", ""), correspondent="a@x.com, b@y.com", max_results=0))
    assert "20CVD006144" in terms.phrases
    assert terms.keywords == ("motion",)
    assert terms.addresses == ("a@x.com", "b@y.com")
    assert terms.max_results > 0
    assert _terms(MailQuery(max_results=7)).max_results == 7


def test_render_query_gmail_syntax():
    q = _render_query(_terms(MailQuery(
        case_number="20-CVD-6144",
        keywords=("motion", "notice of hearing"),
        correspondent="white@example.com",
        after=date(2024, 3, 1),
        before=date(2024, 4, 1),
    )))
    assert q.startswith('("20CVD006144" OR ')
    assert '(motion OR "notice of hearing")' in q
    assert "(from:white@example.com OR to:white@example.com)" in q
    assert q.endswith("after:2024/03/01 before:2024/04/01")
    multiple_addresses = _render_query(_terms(MailQuery(correspondent="a@example.com b@example.com")))
    assert multiple_addresses == "(from:a@example.com OR to:a@example.com OR from:b@example.com OR to:b@example.com)"
    assert _render_query(_terms(MailQuery(case_number="free text"))) == "free text"
    assert _render_query(_terms(MailQuery())) == ""


# --------------------------------------------------------------------------- #
# Date headers
# --------------------------------------------------------------------------- #


def test_parse_date_is_aware_or_none():
    aware = _parse_date("Fri, 01 Mar 2024 07:00:00 -0500")
    assert aware is not None and aware.utcoffset() is not None
    assert aware.astimezone(timezone.utc) == datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)
    naive_zone = _parse_date("Fri, 01 Mar 2024 12:00:00 -0000")
    assert naive_zone is not None and naive_zone.tzinfo is timezone.utc
    loose = _parse_date("sent on 1 Mar 2024 or so")
    assert loose == datetime(2024, 3, 1, tzinfo=timezone.utc)
    assert _parse_date("") is None and _parse_date("not a date") is None


# --------------------------------------------------------------------------- #
# Gmail payloads
# --------------------------------------------------------------------------- #


_RESOURCE = {
    "id": "abc",
    "threadId": "thr",
    "payload": {
        "mimeType": "multipart/mixed",
        "headers": [
            {"name": "From", "value": "White <white@example.com>"},
            {"name": "To", "value": "me@example.com"},
            {"name": "Subject", "value": "Re: hearing"},
            {"name": "Date", "value": "Fri, 01 Mar 2024 12:00:00 +0000"},
        ],
        "parts": [
            {
                "mimeType": "multipart/alternative",
                "parts": [
                    {"mimeType": "text/plain", "body": {"data": _b64("See attached.\nThanks")}},
                    {"mimeType": "text/html", "body": {"data": _b64("<p>See attached.</p>")}},
                ],
            },
            {"mimeType": "application/pdf", "filename": "notice.pdf", "body": {"attachmentId": "att-1", "size": 10}},
            {"mimeType": "image/png", "filename": "", "body": {"attachmentId": "inline-1"}},
        ],
    },
}


def test_head_and_message_from_resource():
    head = _head_from_resource("abc", _RESOURCE)
    assert (head.thread_id, head.subject, head.from_addr, head.to_addr) == ("thr", "Re: hearing", "White <white@example.com>", "me@example.com")
    assert head.sent_at == datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)
    assert head.attachment_count == 1, "inline parts without a filename are not attachments"
    message = _message_from_resource("abc", _RESOURCE)
    assert message.body == "See attached.\nThanks"
    assert [(a.name, a.attachment_id) for a in message.attachments] == [("notice.pdf", "att-1")]


def test_html_only_body_is_stripped():
    resource = {"payload": {"mimeType": "text/html", "headers": [], "body": {"data": _b64("<b>Hi &amp; bye</b>")}}}
    assert _message_from_resource("x", resource).body == "Hi & bye"
    assert _head_from_resource("x", resource).sent_at is None


def test_unique_name(tmp_path: Path):
    assert _unique_name(tmp_path, "a.pdf") == "a.pdf"
    (tmp_path / "a.pdf").write_bytes(b"x")
    assert _unique_name(tmp_path, "a.pdf") == "a_0001.pdf"


# --------------------------------------------------------------------------- #
# Importer: a failed message leaves nothing behind
# --------------------------------------------------------------------------- #


@pytest.fixture
def importer(tmp_path: Path):
    db = tmp_path / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)
    cases = ProductionCaseRegistry(db, auth)
    mailbox = FakeMailbox(tmp_path)
    imp = ProductionMailImporter(db, auth, cases, transport=mailbox)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    imp.connect(session, mailbox.credentials_path)
    sent = datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)
    mailbox.add("ok", subject="fine", from_addr="a@x.com", to_addr=mailbox.user_email, sent_at=sent, body="ok")
    mailbox.add("bad", subject="broken", from_addr="a@x.com", to_addr=mailbox.user_email, sent_at=sent,
                attachments={"x.bin": b"1"})
    return imp, mailbox, session, case


def test_failed_message_gets_no_row_and_no_files(importer, tmp_path: Path):
    imp, mailbox, session, case = importer
    dest = tmp_path / "dest"
    dest.mkdir()
    mailbox.fail.add("bad")
    report = imp.import_messages(session, case.id, ["bad", "ok", "ok"], str(dest))
    assert (report.imported, report.skipped, report.failed) == (1, 1, ("bad",))
    assert [m.message_id for m in imp.imported(session, case.id)] == ["ok"]
    assert sorted(p.name for p in dest.iterdir() if p.is_file()) == ["2024-03-01 Email Inbound fine.pdf"]
    assert imp.imported(session, case.id)[0].direction is Direction.INBOUND

    mailbox.fail.clear()
    again = imp.import_messages(session, case.id, ["bad"], str(dest))
    assert (again.imported, again.failed) == (1, ())
    names = sorted(p.name for p in dest.iterdir() if p.is_file())
    assert names == ["2024-03-01 Attachment x.bin", "2024-03-01 Email Inbound broken.pdf", "2024-03-01 Email Inbound fine.pdf"]


def test_search_prunes_import_records_when_files_are_missing(importer, tmp_path: Path):
    imp, _, session, case = importer
    dest = tmp_path / "dest"
    dest.mkdir()
    imp.import_messages(session, case.id, ["ok"], str(dest))
    record = imp.imported(session, case.id)[0]
    Path(record.files[0]).unlink()

    results = imp.search(session, case.id, MailQuery(keywords=("fine",)))

    assert len(results) == 1 and not results[0].imported
    assert imp.imported(session, case.id) == []


def test_attachment_failure_removes_partial_files(importer, tmp_path: Path, monkeypatch):
    imp, mailbox, session, case = importer
    dest = tmp_path / "dest"
    dest.mkdir()

    def boom(message_id: str, attachment_id: str) -> bytes:
        raise MailTransportError(attachment_id)

    monkeypatch.setattr(mailbox, "attachment", boom)
    report = imp.import_messages(session, case.id, ["bad"], str(dest))
    assert report.failed == ("bad",)
    assert list(dest.iterdir()) == [], "the body PDF written before the attachment failed is removed"
    assert imp.imported(session, case.id) == []


def test_disconnect_forgets_token_each_time(importer):
    imp, mailbox, session, _ = importer
    imp.disconnect(session)
    imp.disconnect(session)
    assert mailbox.disconnects == 2 and not mailbox.connected


# --------------------------------------------------------------------------- #
# Body PDF
# --------------------------------------------------------------------------- #


def test_body_pdf_holds_headers_and_whole_body(importer, tmp_path: Path):
    fitz = pytest.importorskip("fitz")
    imp, mailbox, session, case = importer
    dest = tmp_path / "dest"
    dest.mkdir()
    body = "Line one\n" + "x" * 400 + "\n" + "\n".join(f"para {i}" for i in range(80))
    mailbox.add("long", subject="Long one", from_addr="a@x.com", to_addr=mailbox.user_email,
                sent_at=datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc), body=body)
    imp.import_messages(session, case.id, ["long"], str(dest))
    pdf_path = imp.imported(session, case.id)[0].files[0]
    with fitz.open(pdf_path) as doc:
        text = "".join(page.get_text() for page in doc)
        assert doc.page_count >= 2
    for expected in ("INBOUND EMAIL RECORD", "From: a@x.com", f"To: {mailbox.user_email}", "Date: Fri, 01 Mar 2024", "Subject: Long one", "para 79"):
        assert expected in text
    assert text.count("x") >= 400, "every wrapped body line is on the page"


# --------------------------------------------------------------------------- #
# Gmail transport: a dead cached token does not block sign-in
# --------------------------------------------------------------------------- #


def test_dead_token_is_dropped_and_signin_runs_again(tmp_path: Path, monkeypatch):
    """A token issued by a deleted OAuth client fails to refresh with
    ``RefreshError`` ('deleted_client'); connect discards it and signs in
    again with the current client file."""
    pytest.importorskip("google_auth_oauthlib")
    pytest.importorskip("googleapiclient")
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    import googleapiclient.discovery as discovery

    from src.features.mail import _GmailTransport

    class DeadCreds:
        valid = False
        expired = True
        refresh_token = "stale"

        def refresh(self, _request):
            raise RefreshError("deleted_client: The OAuth client was deleted.")

    class FreshCreds:
        valid = True

        def to_json(self):
            return '{"fresh": true}'

    class Flow:
        def run_local_server(self, **_kw):
            return FreshCreds()

    class Service:
        def users(self):
            return self

        def getProfile(self, userId):
            return self

        def execute(self):
            return {"emailAddress": "me@example.com"}

    token = tmp_path / "gmail_token.json"
    token.write_text('{"old": true}', encoding="utf-8")
    client = tmp_path / "credentials.json"
    client.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(Credentials, "from_authorized_user_file", classmethod(lambda cls, *a, **k: DeadCreds()))
    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file", classmethod(lambda cls, *a, **k: Flow()))
    monkeypatch.setattr(discovery, "build", lambda *a, **k: Service())

    assert _GmailTransport(token).connect(client) == "me@example.com"
    assert token.read_text(encoding="utf-8") == '{"fresh": true}', "stale token replaced by the new one"


def test_last_search_survives_a_restart(importer, tmp_path: Path):
    imp, mailbox, session, case = importer
    query = MailQuery(case_number="20-CVD-6144", keywords=("fine", "broken"), after=date(2024, 1, 1), max_results=7)
    imp.search(session, case.id, query)
    reopened = ProductionMailImporter(tmp_path / "cases.db", imp._auth, imp._cases, transport=mailbox)
    last = reopened.last_search(session, case.id)
    assert last is not None and last.query == query
    assert last.searched_at.tzinfo is not None
