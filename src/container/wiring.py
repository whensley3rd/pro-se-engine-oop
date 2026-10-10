"""Composition root.

Two builders, one per environment. Add a third (``build_staging``, ...) rather
than sprinkling ``if`` statements through the UI or the features.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from contracts import (
    CaseRegistry,
    Classifier,
    DocketSearcher,
    FileIntake,
    MailImporter,
    Normalizer,
    ProposalReview,
    UserAuthenticator,
)
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionFileIntake
from src.ui.mocks import (
    MockAuthenticator,
    MockCaseRegistry,
    MockDocketSearcher,
    MockFileIntake,
    MockMailbox,
    MockMailImporter,
    MockNormalizer,
    MockPortal,
    build_mock_catalog,
)


@dataclass(frozen=True)
class Services:
    """Everything the UI needs, already constructed. A service left ``None``
    has no implementation in this environment yet and its tab is not shown."""

    authenticator: UserAuthenticator
    cases: CaseRegistry
    intake: FileIntake
    normalizer: Normalizer | None = None
    classifier: Classifier | None = None
    review: ProposalReview | None = None
    docket: DocketSearcher | None = None
    mail: MailImporter | None = None


def build_mock() -> Services:
    """In-memory services. Pre-seeded with ``demo`` / ``demo1234``, a portal
    showing one case and a mailbox holding two messages (connect with the
    literal path ``mock-credentials.json``). Normalized files go to a fresh
    temporary workspace."""
    auth = MockAuthenticator()
    cases = MockCaseRegistry(auth)
    intake = MockFileIntake(auth, cases)
    _registry, _vocabulary, _rules, classifier, review = build_mock_catalog(auth, cases, intake)
    workspace = Path(tempfile.mkdtemp(prefix="pro-se-mock-"))
    portal = MockPortal()
    portal.publish(
        "20CVD006144-590",
        style="HENSLEY V. CIONE",
        case_type="CVD",
        status="Pending",
        filed_date=date(2020, 5, 1),
        location="Mecklenburg",
        judge="Culler, Jena",
        events=(("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020 09:00 AM"),),
    )
    mailbox = MockMailbox()
    sent = datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)
    mailbox.add(
        "m1", subject="Re: 20-CVD-6144 hearing", from_addr="counsel@example.com", to_addr=mailbox.user_email,
        sent_at=sent, body="See attached notice.", attachments={"notice.pdf": b"%PDF-1.4\n%%EOF\n"},
    )
    mailbox.add(
        "m2", subject="Case 20CVD006144-590 reply", from_addr=mailbox.user_email, to_addr="counsel@example.com",
        sent_at=sent, body="Received, thank you.",
    )
    return Services(
        authenticator=auth,
        cases=cases,
        intake=intake,
        normalizer=MockNormalizer(auth, cases, workspace),
        classifier=classifier,
        review=review,
        docket=MockDocketSearcher(auth, cases, portal),
        mail=MockMailImporter(auth, cases, mailbox),
    )


def build_production(db_path: str | Path) -> Services:
    """SQLite-backed services sharing one database file. The normalize,
    catalog, docket and mail services are wired here once their feature
    branches merge; until then their tabs are absent."""
    auth = ProductionAuthenticator(db_path)
    cases = ProductionCaseRegistry(db_path, auth)
    return Services(
        authenticator=auth,
        cases=cases,
        intake=ProductionFileIntake(db_path, auth, cases),
    )
