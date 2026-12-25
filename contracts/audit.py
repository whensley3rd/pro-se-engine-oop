"""Contract: random audit samples for a human to check.

Every method takes the caller's ``Session`` and raises ``SessionExpiredError``
if the authenticator no longer recognises it, before any other check.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from contracts.auth import Session
from contracts.errors import AppError


class AuditPhase(str, Enum):
    INTAKE = "intake"
    PROPOSAL = "proposal"
    INVENTORY = "inventory"


@dataclass(frozen=True)
class AuditItem:
    """``detail`` is the medium, the match status or the event date."""

    phase: AuditPhase
    record_id: str
    file_id: str
    filename: str
    doc_type: str
    detail: str


@dataclass(frozen=True)
class AuditReport:
    """The same ``seed`` over unchanged records draws the same items.
    ``report_path`` is empty when no folder was given."""

    generated_at: datetime
    seed: int
    items: tuple[AuditItem, ...]
    report_path: str = ""


class AuditError(AppError):
    """Base class for audit failures."""


class InvalidAuditError(AuditError):
    """``size`` is below 1, or ``dest_folder`` cannot take the report."""


class AuditSampler(ABC):
    @abstractmethod
    def sample(
        self,
        session: Session,
        case_id: int,
        size: int = 10,
        seed: int | None = None,
        run_id: str = "",
        dest_folder: str = "",
    ) -> AuditReport:
        """Up to ``size`` random records from each phase. ``run_id`` limits
        proposals to one classifier run. With ``dest_folder`` the report is
        also written there as a new CSV file; nothing is overwritten.

        Raises:
            InvalidAuditError, CaseNotFoundError, SessionExpiredError, StorageError.
        """
