"""Contract tests for ``MailImporter``.

Driven through the ``mailbox`` controller the builder returns (see
``conftest.py``); the production class must be wired to a fake transport.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from contracts import (
    MAIL_ORIGINALS_FOLDER,
    AppError,
    CaseNotFoundError,
    CredentialsNotFoundError,
    Direction,
    ImportAbortedError,
    ImportedMessage,
    ImportReport,
    LastMailSearch,
    MailAccount,
    MailError,
    MailQuery,
    MailSummary,
    NotConnectedError,
    Progress,
    RootNotFoundError,
    Session,
    SessionExpiredError,
)

SENT = datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def logged_in(mail_services):
    auth, cases, importer, mailbox = mail_services
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    mailbox.add("m1", subject="Re: 20-CVD-6144 hearing", from_addr="white@example.com", to_addr=mailbox.user_email,
                sent_at=SENT, body="See attached.", attachments={"notice.pdf": b"%PDF-1.4\n%%EOF\n"})
    mailbox.add("m2", subject="Case 20CVD006144-590 reply", from_addr=mailbox.user_email, to_addr="white@example.com",
                sent_at=SENT, body="Received.")
    mailbox.add("m3", subject="Unrelated newsletter", from_addr="news@example.com", to_addr=mailbox.user_email,
                sent_at=SENT, body="Hi")
    return auth, cases, importer, mailbox, session, case


@pytest.fixture
def connected(logged_in):
    auth, cases, importer, mailbox, session, case = logged_in
    importer.connect(session, mailbox.credentials_path)
    return auth, importer, mailbox, session, case


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (MailError, CredentialsNotFoundError, NotConnectedError, ImportAbortedError):
        assert issubclass(exc, AppError)


def test_query_defaults():
    q = MailQuery()
    assert (q.case_number, q.keywords, q.correspondent, q.after, q.before, q.max_results) == ("", (), "", None, None, 0)


# --------------------------------------------------------------------------- #
# connect / account
# --------------------------------------------------------------------------- #


def test_connect_requires_credentials(logged_in, tmp_path: Path):
    _, _, importer, _, session, _ = logged_in
    with pytest.raises(CredentialsNotFoundError):
        importer.connect(session, str(tmp_path / "missing.json"))
    with pytest.raises(NotConnectedError):
        importer.account(session)
    with pytest.raises(NotConnectedError):
        importer.search(session, 1, MailQuery(case_number="20-CVD-6144"))


def test_connect_and_disconnect(logged_in):
    _, _, importer, mailbox, session, _ = logged_in
    account = importer.connect(session, mailbox.credentials_path)
    assert isinstance(account, MailAccount)
    assert account.email == mailbox.user_email and account.connected_at.tzinfo is not None
    assert importer.account(session) == account
    importer.disconnect(session)
    importer.disconnect(session)  # idempotent
    with pytest.raises(NotConnectedError):
        importer.account(session)


# --------------------------------------------------------------------------- #
# search
# --------------------------------------------------------------------------- #


def test_search_by_case_number_matches_every_rendering(connected):
    _, importer, mailbox, session, case = connected
    rows = importer.search(session, case.id, MailQuery(case_number="20-CVD-6144"))
    assert {r.message_id for r in rows} == {"m1", "m2"}
    by_id = {r.message_id: r for r in rows}
    assert isinstance(by_id["m1"], MailSummary)
    assert by_id["m1"].direction is Direction.INBOUND and by_id["m2"].direction is Direction.OUTBOUND
    assert by_id["m1"].attachment_count == 1 and by_id["m2"].attachment_count == 0
    assert all(not r.imported for r in rows)
    assert all(r.sent_at is None or r.sent_at.tzinfo is not None for r in rows)


def test_search_by_keyword_and_correspondent(connected):
    _, importer, _, session, case = connected
    assert {r.message_id for r in importer.search(session, case.id, MailQuery(keywords=("newsletter",)))} == {"m3"}
    assert {r.message_id for r in importer.search(session, case.id, MailQuery(correspondent="white@example.com"))} == {"m1", "m2"}
    assert importer.search(session, case.id, MailQuery(keywords=("nothing-matches-this",))) == []


# --------------------------------------------------------------------------- #
# import
# --------------------------------------------------------------------------- #


def test_import_writes_files_and_dedups(connected, tmp_path: Path):
    _, importer, _, session, case = connected
    dest = tmp_path / "normalized"
    dest.mkdir()
    report = importer.import_messages(session, case.id, ["m1", "m2"], str(dest))
    assert isinstance(report, ImportReport)
    assert (report.imported, report.skipped, report.failed) == (2, 0, ())
    assert report.started_at.tzinfo is not None

    rows = importer.imported(session, case.id)
    assert [r.message_id for r in rows] == ["m1", "m2"]
    m1 = rows[0]
    assert isinstance(m1, ImportedMessage)
    assert m1.direction is Direction.INBOUND and m1.imported_at.tzinfo is not None
    assert len(m1.files) == 3, "body PDF, one attachment, the original"
    for f in m1.files:
        assert Path(f).is_absolute() and Path(f).is_file() and dest in Path(f).parents
    assert Path(m1.files[0]).suffix.lower() == ".pdf"
    assert Path(m1.files[1]).name.endswith("notice.pdf")

    again = importer.import_messages(session, case.id, ["m1", "m2", "m3"], str(dest))
    assert (again.imported, again.skipped) == (1, 2)
    assert {r.message_id for r in importer.search(session, case.id, MailQuery(case_number="20-CVD-6144")) if r.imported} == {"m1", "m2"}


def test_import_needs_dest_folder_and_connection(connected, tmp_path: Path):
    _, importer, _, session, case = connected
    with pytest.raises(RootNotFoundError):
        importer.import_messages(session, case.id, ["m1"], str(tmp_path / "missing"))
    importer.disconnect(session)
    dest = tmp_path / "normalized"
    dest.mkdir()
    with pytest.raises(NotConnectedError):
        importer.import_messages(session, case.id, ["m1"], str(dest))
    assert importer.imported(session, case.id) == []


def test_stop_aborts_and_progress_reported(connected, tmp_path: Path):
    _, importer, _, session, case = connected
    dest = tmp_path / "normalized"
    dest.mkdir()
    with pytest.raises(ImportAbortedError):
        importer.import_messages(session, case.id, ["m1", "m2"], str(dest), stop=lambda: True)
    ticks: list[Progress] = []
    importer.import_messages(session, case.id, ["m1"], str(dest), on_progress=ticks.append)
    assert ticks and {t.phase for t in ticks} <= {"fetch", "write"}


def test_unknown_session_rejected(connected):
    _, importer, _, session, case = connected
    forged = Session(token="not-a-real-token", user=session.user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        importer.search(forged, case.id, MailQuery())
    with pytest.raises(SessionExpiredError):
        importer.imported(forged, case.id)


# --------------------------------------------------------------------------- #
# Re-import missing files, remember the last search (#50).
# --------------------------------------------------------------------------- #


def test_prune_missing_lets_deleted_imports_come_back(connected, tmp_path: Path):
    _, importer, _, session, case = connected
    assert importer.prune_missing(session, case.id) == 0
    dest = tmp_path / "normalized"
    dest.mkdir()
    importer.import_messages(session, case.id, ["m1", "m2"], str(dest))
    m1 = next(m for m in importer.imported(session, case.id) if m.message_id == "m1")
    for f in m1.files:
        Path(f).unlink()

    assert importer.prune_missing(session, case.id) == 1
    assert [m.message_id for m in importer.imported(session, case.id)] == ["m2"]
    flags = {r.message_id: r.imported for r in importer.search(session, case.id, MailQuery(case_number="20-CVD-6144"))}
    assert flags == {"m1": False, "m2": True}
    again = importer.import_messages(session, case.id, ["m1", "m2"], str(dest))
    assert (again.imported, again.skipped) == (1, 1)
    assert importer.prune_missing(session, case.id) == 0


def test_prune_missing_keeps_records_with_any_file_left(connected, tmp_path: Path):
    _, importer, _, session, case = connected
    dest = tmp_path / "normalized"
    dest.mkdir()
    importer.import_messages(session, case.id, ["m1"], str(dest))
    (m1,) = importer.imported(session, case.id)
    assert len(m1.files) == 3
    Path(m1.files[1]).unlink()
    assert importer.prune_missing(session, case.id) == 0
    assert importer.imported(session, case.id) == [m1]


def test_last_search_remembers_the_query(connected):
    _, importer, _, session, case = connected
    assert importer.last_search(session, case.id) is None
    query = MailQuery(keywords=("hearing",), correspondent="white@example.com", max_results=5)
    importer.search(session, case.id, query)
    last = importer.last_search(session, case.id)
    assert isinstance(last, LastMailSearch)
    assert last.query == query
    assert last.searched_at.tzinfo is not None
    importer.disconnect(session)
    assert importer.last_search(session, case.id) == last


def test_prune_and_last_search_check_session_and_case(connected):
    _, importer, _, session, case = connected
    with pytest.raises(CaseNotFoundError):
        importer.prune_missing(session, case.id + 999)
    with pytest.raises(CaseNotFoundError):
        importer.last_search(session, case.id + 999)
    forged = Session(token="not-a-real-token", user=session.user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        importer.prune_missing(forged, case.id)
    with pytest.raises(SessionExpiredError):
        importer.last_search(forged, case.id)


def test_partially_deleted_import_shows_as_new_and_reimports_in_place(connected, tmp_path: Path):
    _, importer, _, session, case = connected
    dest = tmp_path / "normalized"
    dest.mkdir()
    importer.import_messages(session, case.id, ["m1"], str(dest))
    (m1,) = importer.imported(session, case.id)
    Path(m1.files[1]).unlink()
    flags = {r.message_id: r.imported for r in importer.search(session, case.id, MailQuery(case_number="20-CVD-6144"))}
    assert flags["m1"] is False
    report = importer.import_messages(session, case.id, ["m1"], str(dest))
    assert (report.imported, report.skipped) == (1, 0)
    (again,) = importer.imported(session, case.id)
    assert all(Path(f).is_file() for f in again.files)
    on_disk = sorted(str(p) for p in dest.rglob("*") if p.is_file())
    assert on_disk == sorted(again.files)


def test_the_original_message_is_kept(connected, tmp_path: Path):
    _auth, importer, mailbox, session, case = connected
    dest = tmp_path / "originals-kept"
    dest.mkdir()
    mailbox.add("m9", subject="20CVD006144 hearing", from_addr="a@example.com", to_addr="me@example.com",
                sent_at=None, body="see you there")
    importer.import_messages(session, case.id, ["m9"], str(dest))
    (message,) = importer.imported(session, case.id)
    original = Path(message.files[-1])
    assert original.parent.name == MAIL_ORIGINALS_FOLDER and original.suffix == ".eml"
    assert b"20CVD006144 hearing" in original.read_bytes()
