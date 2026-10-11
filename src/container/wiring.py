"""Composition root.

Two builders, one per environment. Add a third (``build_staging``, ...) rather
than sprinkling ``if`` statements through the UI or the features.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from contracts import (
    CaseRegistry,
    CheckId,
    Classifier,
    DocketScheduler,
    DocketSearcher,
    FileIntake,
    FormsDownloader,
    FormsListing,
    MailImporter,
    Normalizer,
    Notifier,
    ProposalReview,
    SetupChecker,
    UserAuthenticator,
)
from src.container.notifying import _NotifyingScheduler
from src.features import (
    ProductionAuthenticator,
    ProductionCaseRegistry,
    ProductionDocketSearcher,
    ProductionFileIntake,
    ProductionMailImporter,
    ProductionNormalizer,
    ProductionNotifier,
)
from src.ui.mocks import (
    MockAuthenticator,
    MockCaseRegistry,
    MockDocketScheduler,
    MockDocketSearcher,
    MockEnv,
    MockFileIntake,
    MockFormsDownloader,
    MockFormsSite,
    MockMailbox,
    MockMailImporter,
    MockNormalizer,
    MockNotifier,
    MockOutbox,
    MockPortal,
    MockSetupChecker,
    build_mock_catalog,
)


class _WallClock:
    """The scheduler's clock in the demo: real time, so "Run if due" means
    what it says. ``advance`` exists for symmetry with the test clock."""

    def __init__(self) -> None:
        self._offset = timedelta()

    def now(self) -> datetime:
        return datetime.now(timezone.utc) + self._offset

    def advance(self, minutes: float) -> None:
        self._offset += timedelta(minutes=minutes)


@dataclass(frozen=True)
class Services:
    """Everything the UI needs, already constructed. A service left ``None``
    has no implementation in this environment yet and its tab is not shown.

    ``notifier`` is the one service the UI never sees: it has no screen and
    ``main.py`` does not pass it to ``MainWindow``. It is held here so the
    container can hand it to the scheduler decorator (see ``notifying.py``)
    and so tests can check it was built."""

    authenticator: UserAuthenticator
    cases: CaseRegistry
    intake: FileIntake
    normalizer: Normalizer | None = None
    classifier: Classifier | None = None
    review: ProposalReview | None = None
    docket: DocketSearcher | None = None
    mail: MailImporter | None = None
    scheduler: DocketScheduler | None = None
    forms: FormsDownloader | None = None
    setup: SetupChecker | None = None
    notifier: Notifier | None = None


def build_mock() -> Services:
    """In-memory services. Pre-seeded with ``demo`` / ``demo1234``, a portal
    showing one case, a mailbox holding two messages (connect with the
    literal path ``mock-credentials.json``), a forms site with three
    documents and a machine with Chrome installed. Normalized files go to a
    fresh temporary workspace."""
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
    docket = MockDocketSearcher(auth, cases, portal)
    site = MockFormsSite()
    site.publish(FormsListing.AOC_FORMS, "Civil Summons AOC-CV-100", pdf=b"%PDF-1.4\n% AOC-CV-100\n%%EOF\n")
    site.publish(FormsListing.AOC_FORMS, "Complaint for Absolute Divorce", pdf=b"%PDF-1.4\n% divorce\n%%EOF\n")
    site.publish(
        FormsListing.LOCAL_RULES, "Mecklenburg Family Court Rules", pdf=b"%PDF-1.4\n% local\n%%EOF\n", county="Mecklenburg"
    )
    env = MockEnv(log_path=str(workspace / "debug.log"), database_path="in-memory")
    env.install(CheckId.CHROME, r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    env.append_log("mock services started")
    notifier = MockNotifier(auth, MockOutbox())
    scheduler = _NotifyingScheduler(MockDocketScheduler(auth, cases, docket, _WallClock()), docket, notifier)
    return Services(
        authenticator=auth,
        cases=cases,
        intake=intake,
        normalizer=MockNormalizer(auth, cases, workspace),
        classifier=classifier,
        review=review,
        docket=docket,
        mail=MockMailImporter(auth, cases, mailbox),
        scheduler=scheduler,
        forms=MockFormsDownloader(auth, cases, site),
        setup=MockSetupChecker(env),
        notifier=notifier,
    )


def build_production(
    db_path: str | Path,
    *,
    workspace_root: str | Path,
    cdp_url: str,
    token_path: str | Path,
) -> Services:
    """SQLite-backed services sharing one database file.

    ``workspace_root`` is where the normalizer lays out each case's Phase 0
    folders, ``cdp_url`` the debug Chrome the docket searcher attaches to
    (it connects when a search runs, not here) and ``token_path`` where the
    mail importer caches its Gmail OAuth token. The notifier reads its
    master key from the environment when it needs it, through the feature's
    own provider; the container never touches it.

    Nothing here opens a browser, a socket or a mailbox; construction only
    opens the database. The catalog, schedule, forms and setup services
    have no production class yet and stay ``None``, so their tabs are
    absent. Once a ``DocketScheduler`` lands it is wrapped in
    ``_NotifyingScheduler(scheduler, docket, notifier)`` here.
    """
    auth = ProductionAuthenticator(db_path)
    cases = ProductionCaseRegistry(db_path, auth)
    docket = ProductionDocketSearcher(db_path, auth, cases, cdp_url=cdp_url)
    return Services(
        authenticator=auth,
        cases=cases,
        intake=ProductionFileIntake(db_path, auth, cases),
        normalizer=ProductionNormalizer(db_path, auth, cases, workspace_root),
        docket=docket,
        mail=ProductionMailImporter(db_path, auth, cases, token_path=token_path),
        notifier=ProductionNotifier(db_path, auth),
    )
