"""Fake mailbox for the ``MailImporter`` contract tests.

Not a test module: no ``test_`` prefix, so pytest does not collect it.

``FakeMailbox`` is both the *controller* the tests drive (``credentials_path``,
``user_email``, ``add``) and the *transport* ``ProductionMailImporter`` is
wired to, so the importer's own logic (ledger, dedup, naming, body PDF,
progress, stop) runs for real while the Gmail wire format stays out of the
picture. Matching is deliberately simple: phrases and keywords are
case-insensitive substrings of the subject or body, addresses are substrings
of From or To, and groups are AND-ed as ``_SearchTerms`` documents.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path

from contracts import MailTransportError
from src.features.mail import _Attachment, _MailTransport, _Message, _MessageHead, _SearchTerms


@dataclass(frozen=True)
class _Stored:
    head: _MessageHead
    body: str
    attachments: tuple[tuple[str, str, bytes], ...]   # (name, attachment_id, data)


class FakeMailbox(_MailTransport):
    """An in-memory mailbox. ``fail`` holds message ids whose fetch or
    attachment download should raise ``MailTransportError``."""

    def __init__(self, tmp: Path, user_email: str = "me@example.com") -> None:
        self.user_email = user_email
        cred = tmp / "credentials.json"
        cred.write_text(json.dumps({"installed": {"client_id": "fake", "client_secret": "fake"}}), encoding="utf-8")
        self.credentials_path = str(cred)
        self.connected = False
        self.disconnects = 0
        self.fail: set[str] = set()
        self._messages: dict[str, _Stored] = {}

    # -- controller ----------------------------------------------------- #

    def add(
        self,
        message_id: str,
        *,
        subject: str,
        from_addr: str,
        to_addr: str,
        sent_at: datetime | None,
        body: str = "",
        attachments: dict[str, bytes] | None = None,
        thread_id: str = "",
    ) -> None:
        atts = tuple(
            (name, f"{message_id}:att{i}", data) for i, (name, data) in enumerate(sorted((attachments or {}).items()))
        )
        head = _MessageHead(
            message_id=message_id,
            thread_id=thread_id or f"t-{message_id}",
            subject=subject,
            from_addr=from_addr,
            to_addr=to_addr,
            date_header=format_datetime(sent_at) if sent_at else "",
            sent_at=sent_at,
            attachment_count=len(atts),
        )
        self._messages[message_id] = _Stored(head=head, body=body, attachments=atts)

    # -- transport ------------------------------------------------------ #

    def connect(self, credentials_path: Path) -> str:
        self.connected = True
        return self.user_email

    def disconnect(self) -> None:
        self.connected = False
        self.disconnects += 1

    def search(self, terms: _SearchTerms) -> list[str]:
        self._require_connected()
        hits = [mid for mid, stored in self._messages.items() if _matches(stored, terms)]
        return hits[: terms.max_results]

    def head(self, message_id: str) -> _MessageHead:
        return self._stored(message_id).head

    def fetch(self, message_id: str) -> _Message:
        if message_id in self.fail:
            raise MailTransportError(message_id)
        stored = self._stored(message_id)
        return _Message(
            head=stored.head,
            body=stored.body,
            attachments=tuple(_Attachment(name=n, attachment_id=i) for n, i, _ in stored.attachments),
        )

    def original(self, message_id: str) -> bytes:
        head = self._stored(message_id).head
        return f"Message-ID: <{message_id}>\r\nSubject: {head.subject}\r\n\r\n{self._stored(message_id).body}".encode()

    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        for _, att_id, data in self._stored(message_id).attachments:
            if att_id == attachment_id:
                return data
        raise MailTransportError(attachment_id)

    # -- private -------------------------------------------------------- #

    def _require_connected(self) -> None:
        if not self.connected:
            raise MailTransportError("fake mailbox used while disconnected")

    def _stored(self, message_id: str) -> _Stored:
        self._require_connected()
        try:
            return self._messages[message_id]
        except KeyError:
            raise MailTransportError(message_id) from None


def _matches(stored: _Stored, terms: _SearchTerms) -> bool:
    head = stored.head
    text = f"{head.subject}\n{stored.body}".lower()
    addrs = f"{head.from_addr}\n{head.to_addr}".lower()
    if terms.phrases and not any(p.lower() in text for p in terms.phrases):
        return False
    if terms.keywords and not any(k.lower() in text for k in terms.keywords):
        return False
    if terms.addresses and not any(a.lower() in addrs for a in terms.addresses):
        return False
    if terms.after and (head.sent_at is None or head.sent_at.date() < terms.after):
        return False
    if terms.before and (head.sent_at is None or head.sent_at.date() >= terms.before):
        return False
    return True
