"""Composition root.

Two builders, one per environment. Add a third (``build_staging``, ...) rather
than sprinkling ``if`` statements through the UI or the features.
"""

from __future__ import annotations

import tempfile
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from contracts import (
    CaseLedger,
    CaseRegistry,
    CheckId,
    Classifier,
    DocClassRegistry,
    DocFiling,
    DocketScheduler,
    DocketSearcher,
    DocketWorker,
    FileIntake,
    FormsDownloader,
    FormsListing,
    Projector,
    AuditSampler,
    GroupReview,
    InventoryEditor,
    MailImporter,
    Normalizer,
    Notifier,
    ProposalReview,
    RuleAuthoring,
    RuleLibrary,
    Vocabulary,
    SetupChecker,
    UserAuthenticator,
)
from src.container.ledger_sync import _mirror, _mirror_runs, _reading_rules
from src.container.notifying import _NotifyingScheduler
from src.container.docket_worker import build_docket_worker
from src.features import (
    ProductionAuthenticator,
    ProductionCaseLedger,
    ProductionCaseRegistry,
    ProductionClassifier,
    ProductionDocClassRegistry,
    ProductionDocFiling,
    ProductionDocketScheduler,
    ProductionDocketSearcher,
    ProductionDocTypeRegistry,
    ProductionFileIntake,
    ProductionFormsDownloader,
    ProductionProjector,
    ProductionAuditSampler,
    ProductionGroupReview,
    ProductionInventoryEditor,
    ProductionMailImporter,
    ProductionNormalizer,
    ProductionNotifier,
    ProductionProposalReview,
    ProductionRuleLibrary,
    ProductionRuleAuthoring,
    ProductionSetupChecker,
    ProductionVocabulary,
    BackgroundDocketWorker,
)
from src.testing.mocks import (
    MockAuthenticator,
    MockCaseLedger,
    MockCaseRegistry,
    MockDocClassRegistry,
    MockDocFiling,
    MockDocketScheduler,
    MockDocketSearcher,
    MockEnv,
    MockFileIntake,
    MockFormsDownloader,
    MockFormsSite,
    MockInventoryEditor,
    MockMailbox,
    MockMailImporter,
    MockNormalizer,
    MockNotifier,
    MockOutbox,
    MockPortal,
    MockRuleAuthoring,
    MockSetupChecker,
    build_mock_catalog,
)


def _data_dir() -> Path:
    """The data files the repo ships, located relative to this module."""
    return Path(__file__).resolve().parents[2] / "data"


class _WallClock:
    """The scheduler's clock: real time, so "Run if due" means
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
    The notifier is shared by its settings screen and the scheduler decorator."""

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
    docket_worker: DocketWorker | None = None
    rule_authoring: RuleAuthoring | None = None
    classes: DocClassRegistry | None = None
    filing: DocFiling | None = None
    ledger: CaseLedger | None = None
    vocabulary: Vocabulary | None = None
    rules: RuleLibrary | None = None
    projector: Projector | None = None
    audit: AuditSampler | None = None
    grouped: GroupReview | None = None
    editor: InventoryEditor | None = None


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
    doc_classes = MockDocClassRegistry(auth, _data_dir() / "classes.csv")
    scheduler = _NotifyingScheduler(MockDocketScheduler(auth, cases, docket, _WallClock()), docket, notifier)
    return Services(
        authenticator=auth,
        cases=cases,
        intake=intake,
        normalizer=MockNormalizer(auth, cases, workspace),
        classifier=classifier,
        rule_authoring=MockRuleAuthoring(auth, cases, intake, _registry, _vocabulary, _rules, classifier),
        review=review,
        docket=docket,
        docket_worker=BackgroundDocketWorker(lambda: nullcontext(docket)),
        mail=MockMailImporter(auth, cases, mailbox),
        scheduler=scheduler,
        forms=MockFormsDownloader(auth, cases, site),
        setup=MockSetupChecker(env),
        notifier=notifier,
        classes=doc_classes,
        filing=MockDocFiling(auth, cases, doc_classes, review),
        ledger=MockCaseLedger(auth, cases, review),
        vocabulary=_vocabulary,
        rules=_rules,
        projector=ProductionProjector(cases, intake, review),
        audit=ProductionAuditSampler(intake, review),
        grouped=ProductionGroupReview(review),
        editor=MockInventoryEditor(cases, review, _registry, _vocabulary),
    )


def build_production(
    db_path: str | Path,
    *,
    workspace_root: str | Path,
    cdp_url: str,
    token_path: str | Path,
    log_path: str | Path | None = None,
) -> Services:
    """SQLite-backed services sharing one database file.

    ``workspace_root`` is where the normalizer lays out each case's Phase 0
    folders, ``cdp_url`` the debug Chrome the docket searcher attaches to
    (it connects when a search runs, not here) and ``token_path`` where the
    mail importer caches its Gmail OAuth token. The notifier reads its
    master key from the environment when it needs it, through the feature's
    own provider; the container never touches it.

    The catalog uses the starter registry and vocabulary shipped under
    ``data/``, located relative to this module rather than the working
    directory. ``log_path`` points setup diagnostics at the application's
    log; omitted, it defaults to ``debug.log`` beside the database.

    Nothing here opens a browser, a socket or a mailbox; construction only
    opens the database. All production tabs are wired, and scheduled
    searches send change notifications through ``_NotifyingScheduler``.
    """
    auth = ProductionAuthenticator(db_path)
    cases = ProductionCaseRegistry(db_path, auth)
    intake = ProductionFileIntake(db_path, auth, cases)
    data_dir = _data_dir()
    vocabulary_csv = data_dir / "vocabulary.csv"
    registry = ProductionDocTypeRegistry(auth, data_dir / "doc_types", vocabulary_csv)
    vocabulary = ProductionVocabulary(db_path, auth, cases, vocabulary_csv)
    rules = ProductionRuleLibrary(db_path, auth, cases, intake, registry, vocabulary)
    classifier = ProductionClassifier(db_path, auth, cases, intake, registry, rules, vocabulary)
    docket = ProductionDocketSearcher(db_path, auth, cases, cdp_url=cdp_url)
    notifier = ProductionNotifier(db_path, auth)
    doc_classes = ProductionDocClassRegistry(auth, _data_dir() / "classes.csv")
    scheduler = ProductionDocketScheduler(db_path, auth, cases, docket, _WallClock())
    review = ProductionProposalReview(db_path, auth, cases, intake, registry, vocabulary)
    ledger = ProductionCaseLedger(db_path, cases)
    _mirror(ledger, intake, "intake")
    _mirror(ledger, review, "promote", "reject")
    editor = ProductionInventoryEditor(db_path, cases, review, registry, vocabulary)
    _mirror(ledger, editor, "recatalog", "undo")
    _mirror(ledger, rules, "author", "activate", "retire")
    _mirror(ledger, vocabulary, "add_value", "deprecate")
    _mirror(ledger, classifier, "start")
    _mirror_runs(ledger, cases, classifier, "step", "resolve", "resume")
    _reading_rules(ledger, rules)
    # these only read, but must read what the workbook says
    projector = ProductionProjector(cases, intake, review)
    _mirror(ledger, projector, "project")
    _mirror(ledger, rules, "dry_run")
    return Services(
        authenticator=auth,
        cases=cases,
        intake=intake,
        normalizer=ProductionNormalizer(db_path, auth, cases, workspace_root),
        classifier=classifier,
        rule_authoring=ProductionRuleAuthoring(auth, cases, intake, registry, vocabulary, rules, classifier),
        review=review,
        docket=docket,
        docket_worker=build_docket_worker(db_path, cdp_url=cdp_url),
        mail=ProductionMailImporter(db_path, auth, cases, token_path=token_path),
        scheduler=_NotifyingScheduler(scheduler, docket, notifier),
        forms=ProductionFormsDownloader(auth, cases),
        setup=ProductionSetupChecker(db_path, log_path if log_path is not None else Path(db_path).parent / "debug.log"),
        notifier=notifier,
        classes=doc_classes,
        filing=ProductionDocFiling(db_path, auth, cases, doc_classes),
        ledger=ledger,
        vocabulary=vocabulary,
        rules=rules,
        projector=projector,
        audit=ProductionAuditSampler(intake, review),
        grouped=ProductionGroupReview(review),
        editor=editor,
    )
