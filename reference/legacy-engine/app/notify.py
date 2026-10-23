"""Email/SMS notification via Gmail SMTP with Fernet-encrypted password."""
from __future__ import annotations

import logging
import smtplib
from base64 import urlsafe_b64encode, urlsafe_b64decode
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from os import environ, urandom
from typing import List, Optional

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

from app.models import Settings, ChangeRecord

log = logging.getLogger(__name__)

# Salt stored alongside the ciphertext, separated by ":". The salt is raw
# random bytes and may itself contain 0x3a, so decryption must split at the
# fixed salt length — never by searching for the separator.
_SEP = b":"
_SALT_LEN = 16

# Master passphrase comes from the environment, never from source.
_MASTER_ENV_VAR = "PRO_SE_ENGINE_MASTER_KEY"


def _resolve_master(master: Optional[str]) -> str:
    if master:
        return master
    value = environ.get(_MASTER_ENV_VAR, "")
    if not value:
        raise RuntimeError(
            f"SMTP password master passphrase is not configured: set the "
            f"{_MASTER_ENV_VAR} environment variable."
        )
    return value


def _derive_key(passphrase: bytes, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=480_000)
    return urlsafe_b64encode(kdf.derive(passphrase))


def encrypt_password(plaintext: str, master: Optional[str] = None) -> str:
    """Return a base64 blob of salt:ciphertext."""
    master = _resolve_master(master)
    salt = urandom(_SALT_LEN)
    key = _derive_key(master.encode(), salt)
    token = Fernet(key).encrypt(plaintext.encode())
    return urlsafe_b64encode(salt + _SEP + token).decode()


def decrypt_password(blob: str, master: Optional[str] = None) -> str:
    master = _resolve_master(master)
    raw = urlsafe_b64decode(blob.encode())
    salt, sep, token = raw[:_SALT_LEN], raw[_SALT_LEN:_SALT_LEN + 1], raw[_SALT_LEN + 1:]
    if sep != _SEP:
        raise ValueError("Malformed password blob: separator not found at expected offset.")
    key = _derive_key(master.encode(), salt)
    return Fernet(key).decrypt(token).decode()


def send_notification(settings: Settings, changes: List[ChangeRecord]) -> None:
    """Send an email/SMS digest of detected changes."""
    if not changes:
        return
    recipients = [r.strip() for r in settings.notify_recipients.split(",") if r.strip()]
    if not recipients:
        log.warning("No notification recipients configured.")
        return
    if not settings.smtp_user or not settings.smtp_password_enc:
        log.warning("SMTP credentials not configured – skipping notification.")
        return

    try:
        password = decrypt_password(settings.smtp_password_enc)
    except RuntimeError as exc:
        log.error(f"Cannot send notification: {exc}")
        return
    except Exception as exc:
        log.error(
            f"Failed to decrypt SMTP password: {exc}. If {_MASTER_ENV_VAR} was "
            f"changed, re-enter the password in Settings."
        )
        return

    subject, body = _build_message(changes)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = settings.smtp_user
    msg["To"]      = ", ".join(recipients)
    msg.attach(MIMEText(body, "plain"))

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(settings.smtp_user, password)
            smtp.sendmail(settings.smtp_user, recipients, msg.as_string())
        log.info(f"Notification sent to {len(recipients)} recipient(s).")
    except smtplib.SMTPException as exc:
        log.error(f"SMTP error: {exc}")
        raise


def _build_message(changes: List[ChangeRecord]) -> tuple[str, str]:
    subject = f"[NC eCourts] {len(changes)} change(s) detected"
    lines = [
        "NC Tyler eCourts – Change Notification",
        "=" * 40,
        "",
    ]
    for ch in changes:
        lines.append(
            f"  Case:   {ch.case_number}\n"
            f"  Type:   {ch.change_type}\n"
            f"  Before: {ch.old_value or '(none)'}\n"
            f"  After:  {ch.new_value or '(none)'}\n"
            f"  At:     {ch.detected_at}\n"
        )
    body = "\n".join(lines)
    return subject, body
