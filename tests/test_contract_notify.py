"""Contract tests for ``Notifier``.

Driven through the ``outbox`` controller the builder returns (see
``conftest.py``); the production class must be wired to a fake SMTP.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone

import pytest

from contracts import (
    AppError,
    ChangeRecord,
    ChangeType,
    DeliveryError,
    InvalidRecipientError,
    MasterKeyMissingError,
    NoChangesError,
    NotConfiguredError,
    NotificationReceipt,
    NotificationSettings,
    NotifyError,
    Session,
    SessionExpiredError,
)

NOW = datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)
CHANGES = (
    ChangeRecord(1, 1, "20CVD006144-590", ChangeType.STATUS, "Pending", "Disposed", NOW),
    ChangeRecord(2, 1, "20CVD006144-590", ChangeType.EVENTS, "1", "2", NOW),
)
CONFIGURED = NotificationSettings(smtp_user="me@example.com", recipients=("me@example.com", "+15555550100@txt.example.com"))


@pytest.fixture
def logged_in(notify_services):
    auth, notifier, outbox = notify_services
    auth.register("alice", "correct horse")
    return auth, notifier, outbox, auth.login("alice", "correct horse")


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (NotifyError, NotConfiguredError, MasterKeyMissingError, InvalidRecipientError, NoChangesError, DeliveryError):
        assert issubclass(exc, AppError)


def test_settings_defaults_and_no_password_field():
    s = NotificationSettings()
    assert (s.smtp_host, s.smtp_port, s.smtp_user, s.recipients, s.has_password) == ("smtp.gmail.com", 587, "", (), False)
    assert "password" not in {f.name for f in dataclasses.fields(NotificationSettings)}


# --------------------------------------------------------------------------- #
# configure
# --------------------------------------------------------------------------- #


def test_defaults_before_configuration(logged_in):
    _, notifier, _, session = logged_in
    assert notifier.settings(session) == NotificationSettings()


def test_configure_round_trips_and_reports_password_presence(logged_in):
    _, notifier, _, session = logged_in
    stored = notifier.configure(session, CONFIGURED, password="hunter22")
    assert stored == dataclasses.replace(CONFIGURED, has_password=True)
    assert notifier.settings(session) == stored

    kept = notifier.configure(session, dataclasses.replace(CONFIGURED, smtp_port=465), password=None)
    assert kept.has_password and kept.smtp_port == 465
    cleared = notifier.configure(session, CONFIGURED, password="")
    assert not cleared.has_password


@pytest.mark.parametrize(
    "bad",
    [
        {"recipients": ("not-an-address",)},
        {"recipients": ("",)},
        {"smtp_port": 0},
        {"smtp_port": 70000},
    ],
)
def test_invalid_settings_rejected_and_not_stored(logged_in, bad):
    _, notifier, _, session = logged_in
    before = notifier.settings(session)
    with pytest.raises(InvalidRecipientError):
        notifier.configure(session, dataclasses.replace(CONFIGURED, **bad), password="x")
    assert notifier.settings(session) == before


def test_missing_master_key_saves_everything_but_the_password(logged_in):
    _, notifier, outbox, session = logged_in
    outbox.master_key_present = False
    with pytest.raises(MasterKeyMissingError):
        notifier.configure(session, CONFIGURED, password="hunter22")
    stored = notifier.settings(session)
    assert stored == dataclasses.replace(CONFIGURED, has_password=False)


# --------------------------------------------------------------------------- #
# send
# --------------------------------------------------------------------------- #


def test_send_requires_configuration(logged_in):
    _, notifier, outbox, session = logged_in
    with pytest.raises(NotConfiguredError):
        notifier.send(session, CHANGES)
    notifier.configure(session, dataclasses.replace(CONFIGURED, recipients=()), password="hunter22")
    with pytest.raises(NotConfiguredError):
        notifier.send(session, CHANGES)
    notifier.configure(session, CONFIGURED, password="")
    with pytest.raises(NotConfiguredError):
        notifier.send_test(session)
    assert outbox.sent == []


def test_send_delivers_one_message_to_every_recipient(logged_in):
    _, notifier, outbox, session = logged_in
    notifier.configure(session, CONFIGURED, password="hunter22")
    receipt = notifier.send(session, CHANGES)
    assert isinstance(receipt, NotificationReceipt)
    assert receipt.recipients == CONFIGURED.recipients and receipt.change_count == 2
    assert receipt.sent_at.tzinfo is not None
    assert len(outbox.sent) == 1
    recipients, subject, body = outbox.sent[0]
    assert tuple(recipients) == CONFIGURED.recipients
    assert "20CVD006144-590" in body and "hunter22" not in body and "hunter22" not in subject


def test_send_with_no_changes_sends_nothing(logged_in):
    _, notifier, outbox, session = logged_in
    notifier.configure(session, CONFIGURED, password="hunter22")
    with pytest.raises(NoChangesError):
        notifier.send(session, [])
    assert outbox.sent == []


def test_send_test(logged_in):
    _, notifier, outbox, session = logged_in
    notifier.configure(session, CONFIGURED, password="hunter22")
    receipt = notifier.send_test(session)
    assert receipt.change_count == 0 and len(outbox.sent) == 1


def test_unknown_session_rejected(logged_in):
    _, notifier, _, session = logged_in
    forged = Session(token="not-a-real-token", user=session.user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        notifier.settings(forged)
    with pytest.raises(SessionExpiredError):
        notifier.send(forged, CHANGES)
