"""Contract: change notifications by email.

After a docket run finds changes, the container hands them to a ``Notifier``
which emails the configured recipients. The SMTP password is stored
encrypted under a master key the implementation reads from its environment;
it is never returned through this interface, only whether one is stored.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from contracts.auth import Session
from contracts.docket import ChangeRecord
from contracts.errors import AppError


# --------------------------------------------------------------------------- #
# Data contracts
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class NotificationSettings:
    """``has_password`` is read-only information from the store; the value
    passed to ``configure`` is ignored."""

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    recipients: tuple[str, ...] = ()
    has_password: bool = False


@dataclass(frozen=True)
class NotificationReceipt:
    sent_at: datetime
    recipients: tuple[str, ...]
    change_count: int


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #


class NotifyError(AppError):
    """Base class for notification failures."""


class NotConfiguredError(NotifyError):
    """Sending needs a user, a stored password and at least one recipient."""


class MasterKeyMissingError(NotifyError):
    """A password was supplied but no master key is available to encrypt it.
    The rest of the settings were saved."""


class InvalidRecipientError(NotifyError):
    """A recipient is not an email address, or ``smtp_port`` is out of range."""


class NoChangesError(NotifyError):
    """``send`` was called with no changes."""


class DeliveryError(NotifyError):
    """The SMTP server refused the message or could not be reached."""


# --------------------------------------------------------------------------- #
# Interface
# --------------------------------------------------------------------------- #


class Notifier(ABC):
    """Stores SMTP settings and emails change summaries."""

    @abstractmethod
    def settings(self, session: Session) -> NotificationSettings:
        """Current settings; ``has_password`` reflects the store.

        Raises:
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be read.
        """

    @abstractmethod
    def configure(
        self, session: Session, settings: NotificationSettings, password: str | None = None
    ) -> NotificationSettings:
        """Replace the settings. ``password=None`` keeps the stored password,
        ``""`` clears it, anything else replaces it (encrypted).

        Raises:
            InvalidRecipientError: Bad recipient or port; nothing saved.
            MasterKeyMissingError: Password given but no master key; other
                fields saved, password unchanged.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The store could not be written.
        """

    @abstractmethod
    def send(self, session: Session, changes: Sequence[ChangeRecord]) -> NotificationReceipt:
        """Email one message summarising ``changes`` to every recipient.

        Raises:
            NoChangesError: ``changes`` is empty; nothing sent.
            NotConfiguredError: Missing user, password or recipients.
            MasterKeyMissingError: The stored password cannot be decrypted.
            DeliveryError: SMTP failed.
            SessionExpiredError: ``session`` is not valid.
            StorageError: The settings could not be read.
        """

    @abstractmethod
    def send_test(self, session: Session) -> NotificationReceipt:
        """Email a test message to every recipient.

        Raises:
            NotConfiguredError, MasterKeyMissingError, DeliveryError,
            SessionExpiredError, StorageError: As for ``send``.
        """
