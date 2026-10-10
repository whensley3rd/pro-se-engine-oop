"""Composition root.

Two builders, one per environment. Add a third (``build_staging``, ...) rather
than sprinkling ``if`` statements through the UI or the features.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from contracts import CaseRegistry, DataProcessor, FileIntake, UserAuthenticator
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionFileIntake, SQLDataProcessor
from src.ui.mocks import MockAuthenticator, MockCaseRegistry, MockDataProcessor, MockFileIntake


@dataclass(frozen=True)
class Services:
    """Everything the UI needs, already constructed."""

    authenticator: UserAuthenticator
    processor: DataProcessor
    cases: CaseRegistry
    intake: FileIntake


def build_mock() -> Services:
    """In-memory services. Pre-seeded with ``demo`` / ``demo1234``."""
    auth = MockAuthenticator()
    cases = MockCaseRegistry(auth)
    return Services(
        authenticator=auth,
        processor=MockDataProcessor(auth),
        cases=cases,
        intake=MockFileIntake(auth, cases),
    )


def build_production(db_path: str | Path) -> Services:
    """SQLite-backed services sharing one database file."""
    auth = ProductionAuthenticator(db_path)
    cases = ProductionCaseRegistry(db_path, auth)
    return Services(
        authenticator=auth,
        processor=SQLDataProcessor(db_path, auth),
        cases=cases,
        intake=ProductionFileIntake(db_path, auth, cases),
    )
