"""SQLite-backed implementation of ``contracts.Notifier``.

Ported from ``pro-se-litigation-engine/app/notify.py``. The SMTP password is
stored as ``base64(salt + b":" + fernet_token)`` where the Fernet key is
derived from a master passphrase with PBKDF2-HMAC-SHA256. The passphrase is
read from the environment (``PRO_SE_ENGINE_MASTER_KEY``) on every call that
needs it, never at import or construction time, and never stored.

Shares the database file with ``ProductionAuthenticator``; sessions are
validated through the injected authenticator. The SMTP transport is a plain
callable so tests can wire the class to a fake outbox; the default talks to a
real server with ``smtplib``.
"""

from __future__ import annotations

import binascii
import dataclasses
import json
import os
import re
import smtplib
import sqlite3
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Callable, Sequence

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from contracts import (
    ChangeRecord,
    DeliveryError,
    InvalidRecipientError,
    MasterKeyMissingError,
    NoChangesError,
    NotConfiguredError,
    NotificationReceipt,
    NotificationSettings,
    Notifier,
    Session,
    StorageError,
    UserAuthenticator,
)

# Master passphrase comes from the environment, never from source.
MASTER_KEY_ENV_VAR = "PRO_SE_ENGINE_MASTER_KEY"

# Salt stored alongside the ciphertext, separated by ":". The salt is raw
# random bytes and may itself contain 0x3a, so decryption must split at the
# fixed salt length -- never by searching for the separator.
_SEP = b":"
_SALT_LEN = 16
_DEFAULT_KDF_ITERATIONS = 480_000

_SMTP_TIMEOUT_SECONDS = 30
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# transport(host, port, user, password, recipients, subject, body) -> None
Transport = Callable[[str, int, str, str, tuple[str, ...], str, str], None]
MasterKeyProvider = Callable[[], "str | None"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notify_settings (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    smtp_host       TEXT    NOT NULL,
    smtp_port       INTEGER NOT NULL,
    smtp_user       TEXT    NOT NULL,
    recipients_json TEXT    NOT NULL,
    password_enc    TEXT    NOT NULL
);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _master_key_from_env() -> str | None:
    """Read the master passphrase at call time; empty means not configured."""
    return os.environ.get(MASTER_KEY_ENV_VAR) or None


def _smtp_send(
    host: str, port: int, user: str, password: str, recipients: tuple[str, ...], subject: str, body: str
) -> None:
    """Default transport: STARTTLS login and send over ``smtplib``."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(body, "plain"))
    with smtplib.SMTP(host, port, timeout=_SMTP_TIMEOUT_SECONDS) as smtp:
        smtp.ehlo()
        smtp.starttls()
        smtp.login(user, password)
        smtp.sendmail(user, list(recipients), msg.as_string())


class ProductionNotifier(Notifier):
    """SMTP settings in SQLite, password encrypted under a master key.

    Args:
        db_path: Database file, normally the one ``ProductionAuthenticator`` uses.
        authenticator: Validates every session-taking call.
        transport: Delivers one message; defaults to a real SMTP client.
            Raising ``smtplib.SMTPException`` or ``OSError`` from it becomes
            ``DeliveryError``.
        master_key: Zero-argument callable returning the master passphrase
            or ``None`` when there is none. Called on every encrypt/decrypt;
            defaults to reading ``PRO_SE_ENGINE_MASTER_KEY``.
        kdf_iterations: PBKDF2 work factor for the stored password. Lower it
            in tests; never below ~100k in production.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        *,
        transport: Transport | None = None,
        master_key: MasterKeyProvider | None = None,
        kdf_iterations: int = _DEFAULT_KDF_ITERATIONS,
    ) -> None:
        self._auth = authenticator
        self._transport: Transport = transport or _smtp_send
        self._master_key: MasterKeyProvider = master_key or _master_key_from_env
        self._iterations = kdf_iterations
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def settings(self, session: Session) -> NotificationSettings:
        self._auth.current_user(session)
        settings, _blob = self._read()
        return settings

    def configure(
        self, session: Session, settings: NotificationSettings, password: str | None = None
    ) -> NotificationSettings:
        self._auth.current_user(session)
        cleaned = self._validate(settings)
        _current, blob = self._read()

        key_missing = False
        if password is None:
            new_blob = blob
        elif password == "":
            new_blob = ""
        else:
            master = self._master_key()
            if master:
                new_blob = self._encrypt(password, master)
            else:
                # Save everything else rather than losing the other edits;
                # the stored password (if any) is left as it was.
                new_blob = blob
                key_missing = True

        self._write(cleaned, new_blob)
        if key_missing:
            raise MasterKeyMissingError(MASTER_KEY_ENV_VAR)
        return dataclasses.replace(cleaned, has_password=bool(new_blob))

    def send(self, session: Session, changes: Sequence[ChangeRecord]) -> NotificationReceipt:
        self._auth.current_user(session)
        changes = tuple(changes)
        if not changes:
            raise NoChangesError()
        settings, password = self._ready_to_send()
        subject, body = self._build_message(changes)
        return self._deliver(settings, password, subject, body, len(changes))

    def send_test(self, session: Session) -> NotificationReceipt:
        self._auth.current_user(session)
        settings, password = self._ready_to_send()
        subject = "[NC eCourts] SMTP test"
        body = "\n".join(
            [
                "NC Tyler eCourts - Change Notification",
                "=" * 40,
                "",
                "This is a test message. Notification delivery is working.",
                f"  Sent at: {_now().isoformat()}",
                "",
            ]
        )
        return self._deliver(settings, password, subject, body, 0)

    # ------------------------------------------------------------------ #
    # Private helpers: sending
    # ------------------------------------------------------------------ #

    def _ready_to_send(self) -> tuple[NotificationSettings, str]:
        """Settings plus the decrypted password, or the reason sending cannot proceed."""
        settings, blob = self._read()
        if not settings.smtp_user or not blob or not settings.recipients:
            raise NotConfiguredError()
        master = self._master_key()
        if not master:
            raise MasterKeyMissingError(MASTER_KEY_ENV_VAR)
        try:
            password = self._decrypt(blob, master)
        except (InvalidToken, ValueError, binascii.Error) as exc:
            # Wrong or changed master key, or a corrupt blob: the password
            # must be re-entered. Never include the blob in the message.
            raise MasterKeyMissingError(MASTER_KEY_ENV_VAR) from exc
        return settings, password

    def _deliver(
        self, settings: NotificationSettings, password: str, subject: str, body: str, change_count: int
    ) -> NotificationReceipt:
        try:
            self._transport(
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_user,
                password,
                settings.recipients,
                subject,
                body,
            )
        except (smtplib.SMTPException, OSError) as exc:
            raise DeliveryError(type(exc).__name__) from exc
        return NotificationReceipt(sent_at=_now(), recipients=settings.recipients, change_count=change_count)

    @staticmethod
    def _build_message(changes: Sequence[ChangeRecord]) -> tuple[str, str]:
        subject = f"[NC eCourts] {len(changes)} change(s) detected"
        lines = [
            "NC Tyler eCourts - Change Notification",
            "=" * 40,
            "",
        ]
        for ch in changes:
            lines.append(
                f"  Case:   {ch.case_number}\n"
                f"  Type:   {ch.change_type.value}\n"
                f"  Before: {ch.old_value or '(none)'}\n"
                f"  After:  {ch.new_value or '(none)'}\n"
                f"  At:     {ch.detected_at.isoformat()}\n"
            )
        return subject, "\n".join(lines)

    # ------------------------------------------------------------------ #
    # Private helpers: validation and storage
    # ------------------------------------------------------------------ #

    @staticmethod
    def _validate(settings: NotificationSettings) -> NotificationSettings:
        if not 1 <= int(settings.smtp_port) <= 65535:
            raise InvalidRecipientError("smtp_port")
        recipients = tuple(r.strip() for r in settings.recipients)
        for recipient in recipients:
            if not _EMAIL_RE.match(recipient):
                raise InvalidRecipientError(recipient)
        return dataclasses.replace(
            settings,
            smtp_host=settings.smtp_host.strip(),
            smtp_port=int(settings.smtp_port),
            smtp_user=settings.smtp_user.strip(),
            recipients=recipients,
            has_password=False,
        )

    def _read(self) -> tuple[NotificationSettings, str]:
        """Stored settings (``has_password`` set) and the raw password blob."""
        try:
            row = self._db.execute(
                "SELECT smtp_host, smtp_port, smtp_user, recipients_json, password_enc"
                " FROM notify_settings WHERE id = 1"
            ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        if row is None:
            return NotificationSettings(), ""
        host, port, user, recipients_json, blob = row
        settings = NotificationSettings(
            smtp_host=host,
            smtp_port=int(port),
            smtp_user=user,
            recipients=tuple(json.loads(recipients_json)),
            has_password=bool(blob),
        )
        return settings, blob

    def _write(self, settings: NotificationSettings, blob: str) -> None:
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO notify_settings (id, smtp_host, smtp_port, smtp_user, recipients_json, password_enc)"
                    " VALUES (1, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(id) DO UPDATE SET"
                    "   smtp_host = excluded.smtp_host, smtp_port = excluded.smtp_port,"
                    "   smtp_user = excluded.smtp_user, recipients_json = excluded.recipients_json,"
                    "   password_enc = excluded.password_enc",
                    (
                        settings.smtp_host,
                        settings.smtp_port,
                        settings.smtp_user,
                        json.dumps(list(settings.recipients)),
                        blob,
                    ),
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Private helpers: encryption (ported blob format)
    # ------------------------------------------------------------------ #

    def _derive_key(self, passphrase: str, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=self._iterations)
        return urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))

    def _encrypt(self, plaintext: str, master: str) -> str:
        """Return a base64 blob of ``salt:ciphertext``."""
        salt = os.urandom(_SALT_LEN)
        token = Fernet(self._derive_key(master, salt)).encrypt(plaintext.encode("utf-8"))
        return urlsafe_b64encode(salt + _SEP + token).decode("ascii")

    def _decrypt(self, blob: str, master: str) -> str:
        raw = urlsafe_b64decode(blob.encode("ascii"))
        salt, sep, token = raw[:_SALT_LEN], raw[_SALT_LEN : _SALT_LEN + 1], raw[_SALT_LEN + 1 :]
        if sep != _SEP:
            raise ValueError("malformed password blob")
        return Fernet(self._derive_key(master, salt)).decrypt(token).decode("utf-8")
