"""Regression tests for the stored-password blob split in ``ProductionNotifier``.

The blob is ``base64(salt + b":" + fernet_token)`` with a 16-byte random salt
that contains 0x3a about 6% of the time. Splitting at the first ``:``
corrupted those blobs (fixed upstream in pro-se-litigation-engine 820c4a9);
decryption must split at the fixed salt length. No real email is sent: the
transport records into memory.
"""

from __future__ import annotations

import sqlite3
from base64 import urlsafe_b64encode

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from contracts import MasterKeyMissingError, NotificationSettings
from src.features import ProductionAuthenticator, ProductionNotifier

MASTER = "test-master-passphrase"
ITERATIONS = 1_000  # fast for tests
SETTINGS = NotificationSettings(smtp_user="me@example.com", recipients=("me@example.com",))


@pytest.fixture
def wired(tmp_path):
    db = tmp_path / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)
    delivered: list[str] = []

    def transport(host, port, user, password, recipients, subject, body):
        delivered.append(password)

    notifier = ProductionNotifier(db, auth, transport=transport, master_key=lambda: MASTER, kdf_iterations=ITERATIONS)
    auth.register("alice", "correct horse")
    return db, notifier, auth.login("alice", "correct horse"), delivered


def _blob(salt: bytes, plaintext: str) -> str:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    token = Fernet(urlsafe_b64encode(kdf.derive(MASTER.encode("utf-8")))).encrypt(plaintext.encode("utf-8"))
    return urlsafe_b64encode(salt + b":" + token).decode("ascii")


def _store_blob(db, blob: str) -> None:
    with sqlite3.connect(str(db)) as conn:
        conn.execute("UPDATE notify_settings SET password_enc = ? WHERE id = 1", (blob,))


def test_stored_password_round_trips(wired):
    _, notifier, session, delivered = wired
    notifier.configure(session, SETTINGS, password="s3cret")
    notifier.send_test(session)
    assert delivered == ["s3cret"]


def test_salt_of_all_separator_bytes_still_decrypts(wired):
    db, notifier, session, delivered = wired
    notifier.configure(session, SETTINGS, password="placeholder")
    _store_blob(db, _blob(b":" * 16, "s3cret"))
    notifier.send_test(session)
    assert delivered == ["s3cret"]


def test_malformed_blob_raises_contract_error(wired):
    db, notifier, session, delivered = wired
    notifier.configure(session, SETTINGS, password="placeholder")
    _store_blob(db, urlsafe_b64encode(b"x" * 40).decode("ascii"))  # no separator at offset 16
    with pytest.raises(MasterKeyMissingError):
        notifier.send_test(session)
    assert delivered == []
