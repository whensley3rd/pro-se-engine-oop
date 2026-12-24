"""Shared fixtures.

The key idea: each ``*_services`` fixture is parametrised over *every*
implementation (mock and production) of one feature. Each
``test_contract_*`` test therefore runs once per implementation with
identical assertions. If a feature session's class passes, it is
substitutable for the mock the UI was built against.

To add an implementation, append one entry to the matching table. A table
with no entries makes its tests *skip* (pytest's ``empty_parameter_set_mark``)
rather than fail, so the suite stays green before a feature session has
delivered a class.

Builder signatures, one per table (``tmp`` is a fresh ``tmp_path``). Every
authenticator comes back with no seeded users; tests register their own.

    IMPLEMENTATIONS[id](tmp, session_ttl)  -> UserAuthenticator
    CASE_IMPLEMENTATIONS[id](tmp)          -> (UserAuthenticator, CaseRegistry)
    INTAKE_IMPLEMENTATIONS[id](tmp)        -> (UserAuthenticator, CaseRegistry, FileIntake)
    NORMALIZE_IMPLEMENTATIONS[id](tmp)     -> (UserAuthenticator, CaseRegistry, Normalizer)
    CATALOG_IMPLEMENTATIONS[id](tmp)       -> CatalogHarness   (see below)
    DOCKET_IMPLEMENTATIONS[id](tmp)        -> (UserAuthenticator, CaseRegistry, DocketSearcher, portal)
    MAIL_IMPLEMENTATIONS[id](tmp)          -> (UserAuthenticator, CaseRegistry, MailImporter, mailbox)
    NOTIFY_IMPLEMENTATIONS[id](tmp)        -> (UserAuthenticator, Notifier, outbox)
    FORMS_IMPLEMENTATIONS[id](tmp)         -> (UserAuthenticator, CaseRegistry, FormsDownloader, site)
    SCHEDULE_IMPLEMENTATIONS[id](tmp)      -> (UserAuthenticator, CaseRegistry, DocketSearcher,
                                               DocketScheduler, portal, clock)
    DIAGNOSTICS_IMPLEMENTATIONS[id](tmp)   -> (SetupChecker, env)
    CLASSES_IMPLEMENTATIONS[id](tmp)       -> (CatalogHarness, DocClassRegistry, DocFiling)
                                               # reading data/classes.csv, sharing the
                                               # harness's authenticator, cases and inventory

The features that talk to the outside world (portal, mailbox, SMTP) are
contract-tested through a *controller* the builder also returns. A builder
for a production class must wire the class to a fake transport that the
controller drives. The controllers' duck-typed surface, as the tests use it:

    portal.publish(case_number, *, style="", case_type="", status="",
                   filed_date=None, location="", judge="", events=())
    portal.update(case_number, **fields)          # change what the portal shows
    portal.incomplete: tuple[str, int, str] | None # (scope, requested page, reason);
                                                  # published cases are the discovered subset
    portal.failing: set[str]                      # case numbers whose fetch raises PortalError, so any
                                                  # search whose results include one is recorded FAILED

    mailbox.credentials_path: str                 # a path connect() accepts
    mailbox.user_email: str                       # the connected account
    mailbox.add(message_id, *, subject, from_addr, to_addr, sent_at,
                body="", attachments=None)        # attachments: {name: bytes}

    outbox.sent: list[tuple[tuple[str, ...], str, str]]   # (recipients, subject, body)
    outbox.master_key_present: bool               # defaults True; set False => MasterKeyMissingError

    site.publish(listing, title, *, pdf=b"...", county="", broken=False)
                                                  # one nccourts.gov item; broken => its page has no PDF
    site.online: bool                             # defaults True; set False => FormsSiteError

    clock.now() -> datetime                       # timezone-aware UTC; the scheduler's only source of time
    clock.advance(minutes)                        # move the clock forward

    env.install(check_id, location)               # CHROME / TESSERACT / GHOSTSCRIPT / DATABASE found there
    env.remove(check_id)                          # ... not found (MISSING)
    env.fail(check_id, error)                     # ... found but failing (ERROR with that raw text)
    env.browser_up: bool                          # whether anything answers at the debug URL
    env.log_path: str                             # where the checker looks for the debug log
    env.append_log(line)                          # write one line to it
    env.break_log(error)                          # make reading it fail with that raw text
                                                  # (a fresh env: DATABASE ok, everything else missing, no log)

``CatalogHarness`` bundles everything the cataloging contract tests need.
``doc_type`` is one registry entry the builder guarantees exists, with at
least one minimum anchor class and no required fields; tests build rules
against it. The registry must also load with every ``document_family`` in
the vocabulary and mark at least one entry ``high_risk``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

import pytest

from contracts import (
    CaseRegistry,
    Classifier,
    DocketSearcher,
    DocType,
    DocTypeRegistry,
    FileIntake,
    MailImporter,
    Normalizer,
    ProposalReview,
    RuleLibrary,
    RuleAuthoring,
    UserAuthenticator,
    Vocabulary,
)
from src.features.ledger import ProductionCaseLedger
from src.features.audit import ProductionAuditSampler
from src.features.grouped import ProductionGroupReview
from src.features.projection import ProductionProjector
from src.features.recatalog import ProductionInventoryEditor
from src.features import (
    BackgroundDocketWorker,
    ProductionAuthenticator,
    ProductionCaseRegistry,
    ProductionClassifier,
    ProductionDocClassRegistry,
    ProductionDocFiling,
    ProductionDocketScheduler,
    ProductionDocketSearcher,
    ProductionDocTypeRegistry,
    ProductionFileIntake,
    ProductionFormsDownloader,
    ProductionMailImporter,
    ProductionNormalizer,
    ProductionNotifier,
    ProductionProposalReview,
    ProductionRuleLibrary,
    ProductionRuleAuthoring,
    ProductionSetupChecker,
    ProductionVocabulary,
)
from src.features.registry import load_registry
from src.testing.mocks import (
    HARNESS_DOC_TYPE,
    MockAuthenticator,
    MockCaseRegistry,
    MockClock,
    MockDocClassRegistry,
    MockDocFiling,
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
    MockRuleAuthoring,
    MockSetupChecker,
    build_mock_catalog,
    MockCaseLedger,
    MockInventoryEditor,
)
from tests.mail_helpers import FakeMailbox
from tests.docket_fake import FakePortal
from tests.forms_fake import FakeFormsSite
from tests.diagnostics_fake import FakeEnv

AuthFactory = Callable[..., UserAuthenticator]

#: The starter registry and vocabulary the repo ships (ported from the original engine).
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DOC_TYPES_DIR = DATA_DIR / "doc_types"
VOCABULARY_CSV = DATA_DIR / "vocabulary.csv"
CLASSES_CSV = DATA_DIR / "classes.csv"


@dataclass(frozen=True)
class CatalogHarness:
    """Everything the registry / rules / classifier / proposals tests need."""

    auth: UserAuthenticator
    cases: CaseRegistry
    intake: FileIntake
    registry: DocTypeRegistry
    vocabulary: Vocabulary
    rules: RuleLibrary
    classifier: Classifier
    review: ProposalReview
    doc_type: DocType
    authoring: RuleAuthoring


# --------------------------------------------------------------------------- #
# auth
# --------------------------------------------------------------------------- #


def _mock(_tmp: Path, ttl: timedelta) -> UserAuthenticator:
    return MockAuthenticator(session_ttl=ttl, seed_demo=False)


def _sql(tmp: Path, ttl: timedelta) -> UserAuthenticator:
    return ProductionAuthenticator(tmp / "test.db", session_ttl=ttl, pbkdf2_iterations=1_000)  # fast for tests


IMPLEMENTATIONS = {"mock": _mock, "sql": _sql}


@pytest.fixture(params=list(IMPLEMENTATIONS), ids=list(IMPLEMENTATIONS))
def make_services(request: pytest.FixtureRequest, tmp_path: Path) -> AuthFactory:
    """Factory: ``make_services(session_ttl=...)`` -> authenticator."""
    builder = IMPLEMENTATIONS[request.param]

    def factory(session_ttl: timedelta = timedelta(hours=1)) -> UserAuthenticator:
        return builder(tmp_path, session_ttl)

    return factory


@pytest.fixture
def services(make_services: AuthFactory) -> UserAuthenticator:
    return make_services()


# --------------------------------------------------------------------------- #
# Per-feature tables
# --------------------------------------------------------------------------- #


def _mock_cases(_tmp: Path) -> tuple[UserAuthenticator, CaseRegistry]:
    auth = MockAuthenticator(seed_demo=False)
    return auth, MockCaseRegistry(auth)


def _production_cases(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry]:
    db = tmp / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)  # fast for tests
    return auth, ProductionCaseRegistry(db, auth)


def _mock_intake(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, FileIntake]:
    auth, cases = _mock_cases(tmp)
    return auth, cases, MockFileIntake(auth, cases)


def _production_intake(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, FileIntake]:
    db = tmp / "cases.db"
    auth, cases = _production_cases(tmp)
    return auth, cases, ProductionFileIntake(db, auth, cases)


def _mock_normalize(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, Normalizer]:
    auth, cases = _mock_cases(tmp)
    return auth, cases, MockNormalizer(auth, cases, tmp / "workspace")


def _mock_catalog(tmp: Path) -> CatalogHarness:
    auth, cases, intake = _mock_intake(tmp)
    registry, vocabulary, rules, classifier, review = build_mock_catalog(auth, cases, intake)
    authoring = MockRuleAuthoring(auth, cases, intake, registry, vocabulary, rules, classifier)
    return CatalogHarness(auth, cases, intake, registry, vocabulary, rules, classifier, review, HARNESS_DOC_TYPE, authoring)


def _production_catalog(tmp: Path) -> CatalogHarness:
    """The five production catalog classes on one database, reading the
    repo's starter registry and vocabulary."""
    db = tmp / "cases.db"
    auth, cases, intake = _production_intake(tmp)
    registry = ProductionDocTypeRegistry(auth, DOC_TYPES_DIR, VOCABULARY_CSV)
    vocabulary = ProductionVocabulary(db, auth, cases, VOCABULARY_CSV)
    rules = ProductionRuleLibrary(db, auth, cases, intake, registry, vocabulary)
    classifier = ProductionClassifier(db, auth, cases, intake, registry, rules, vocabulary)
    review = ProductionProposalReview(db, auth, cases, intake, registry, vocabulary)
    doc_type = load_registry(DOC_TYPES_DIR, VOCABULARY_CSV)[HARNESS_DOC_TYPE.name].doc_type
    authoring = ProductionRuleAuthoring(auth, cases, intake, registry, vocabulary, rules, classifier)
    return CatalogHarness(auth, cases, intake, registry, vocabulary, rules, classifier, review, doc_type, authoring)


def _mock_classes(tmp: Path) -> tuple[Any, ...]:
    harness = _mock_catalog(tmp)
    registry = MockDocClassRegistry(harness.auth, CLASSES_CSV)
    return harness, registry, MockDocFiling(harness.auth, harness.cases, registry, harness.review)


def _production_classes(tmp: Path) -> tuple[Any, ...]:
    harness = _production_catalog(tmp)
    registry = ProductionDocClassRegistry(harness.auth, CLASSES_CSV)
    return harness, registry, ProductionDocFiling(tmp / "cases.db", harness.auth, harness.cases, registry)


def _mock_docket(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, DocketSearcher, MockPortal]:
    auth, cases = _mock_cases(tmp)
    portal = MockPortal()
    return auth, cases, MockDocketSearcher(auth, cases, portal), portal


def _mock_mail(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, MailImporter, MockMailbox]:
    auth, cases = _mock_cases(tmp)
    mailbox = MockMailbox(credentials_path=str(tmp / "mock-credentials.json"))
    return auth, cases, MockMailImporter(auth, cases, mailbox), mailbox


def _mock_notify(tmp: Path) -> tuple[UserAuthenticator, Notifier, MockOutbox]:
    auth = MockAuthenticator()
    outbox = MockOutbox()
    return auth, MockNotifier(auth, outbox), outbox


def _mock_schedule(tmp: Path) -> tuple[Any, ...]:
    auth, cases = _mock_cases(tmp)
    portal = MockPortal()
    searcher = MockDocketSearcher(auth, cases, portal)
    clock = MockClock()
    return auth, cases, searcher, MockDocketScheduler(auth, cases, searcher, clock), portal, clock


def _mock_forms(tmp: Path) -> tuple[Any, ...]:
    auth, cases = _mock_cases(tmp)
    site = MockFormsSite()
    return auth, cases, MockFormsDownloader(auth, cases, site), site


def _mock_diagnostics(tmp: Path) -> tuple[Any, ...]:
    env = MockEnv(log_path=str(tmp / "debug.log"), database_path=str(tmp / "app.db"))
    return MockSetupChecker(env), env


def _production_mail(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, Any, Any]:
    """The production importer wired to the fake mailbox transport."""
    db = tmp / "cases.db"
    auth, cases = _production_cases(tmp)
    mailbox = FakeMailbox(tmp)
    return auth, cases, ProductionMailImporter(db, auth, cases, transport=mailbox), mailbox


def _production_normalize(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, Normalizer]:
    db = tmp / "cases.db"
    auth, cases = _production_cases(tmp)
    return auth, cases, ProductionNormalizer(db, auth, cases, workspace_root=tmp / "workspace")


def _production_docket(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, DocketSearcher, FakePortal]:
    auth, cases = _production_cases(tmp)
    portal = FakePortal()
    return auth, cases, ProductionDocketSearcher(tmp / "cases.db", auth, cases, portal=portal), portal


def _production_forms(tmp: Path) -> tuple[UserAuthenticator, CaseRegistry, Any, FakeFormsSite]:
    """The production downloader wired to the fake nccourts.gov transport."""
    auth, cases = _production_cases(tmp)
    site = FakeFormsSite()
    return auth, cases, ProductionFormsDownloader(auth, cases, transport=site), site


def _production_schedule(tmp: Path) -> tuple[Any, ...]:
    """The production scheduler over the production searcher, the searcher
    wired to the fake portal exactly as ``_production_docket`` does, and a
    controllable clock as the scheduler's only source of time."""
    auth, cases, searcher, portal = _production_docket(tmp)
    clock = MockClock()
    scheduler = ProductionDocketScheduler(tmp / "cases.db", auth, cases, searcher, clock)
    return auth, cases, searcher, scheduler, portal, clock


class _FakeOutbox:
    """Controller for the notify tests: records what the production class
    hands its transport and decides whether a master key is available."""

    def __init__(self) -> None:
        self.sent: list[tuple[tuple[str, ...], str, str]] = []
        self.master_key_present = True

    def deliver(
        self, host: str, port: int, user: str, password: str, recipients: tuple[str, ...], subject: str, body: str
    ) -> None:
        self.sent.append((tuple(recipients), subject, body))

    def master_key(self) -> str | None:
        return "test-master-passphrase" if self.master_key_present else None


def _production_diagnostics(tmp: Path) -> tuple[Any, ...]:
    """The production checker wired to the fake machine; only the
    documents-folder check touches the real file system."""
    env = FakeEnv(log_path=str(tmp / "debug.log"), database_path=str(tmp / "app.db"))
    return ProductionSetupChecker(tmp / "app.db", env.log_path, env=env), env


def _production_notify(tmp: Path) -> tuple[UserAuthenticator, Any, _FakeOutbox]:
    db = tmp / "cases.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)  # fast for tests
    outbox = _FakeOutbox()
    notifier = ProductionNotifier(
        db, auth, transport=outbox.deliver, master_key=outbox.master_key, kdf_iterations=1_000  # fast for tests
    )
    return auth, notifier, outbox


Builder = Callable[[Path], Any]

CASE_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_cases, "production": _production_cases}
INTAKE_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_intake, "production": _production_intake}
NORMALIZE_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_normalize, "production": _production_normalize}
CATALOG_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_catalog, "production": _production_catalog}
DOCKET_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_docket, "production": _production_docket}

# Worker contracts inject an owned context factory, rather than an app's
# already-open services. The same runner supports mock and production graphs.
DOCKET_WORKER_IMPLEMENTATIONS = {"background": BackgroundDocketWorker}


MAIL_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_mail, "production": _production_mail}
NOTIFY_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_notify, "production": _production_notify}
FORMS_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_forms, "production": _production_forms}
SCHEDULE_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_schedule, "production": _production_schedule}
DIAGNOSTICS_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_diagnostics, "production": _production_diagnostics}

def _mock_ledger(tmp: Path) -> tuple[Any, ...]:
    catalog = _mock_catalog(tmp)
    return catalog, MockCaseLedger(catalog.auth, catalog.cases, catalog.review)


def _production_ledger(tmp: Path) -> tuple[Any, ...]:
    catalog = _production_catalog(tmp)
    return catalog, ProductionCaseLedger(tmp / "cases.db", catalog.cases)


LEDGER_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_ledger, "production": _production_ledger}
def _mock_editor(tmp: Path) -> tuple[Any, ...]:
    catalog = _mock_catalog(tmp)
    return catalog, MockInventoryEditor(catalog.cases, catalog.review, catalog.registry, catalog.vocabulary)


def _production_editor(tmp: Path) -> tuple[Any, ...]:
    catalog = _production_catalog(tmp)
    editor = ProductionInventoryEditor(tmp / "cases.db", catalog.cases, catalog.review, catalog.registry, catalog.vocabulary)
    return catalog, editor


EDITOR_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_editor, "production": _production_editor}
def _over(builder: Builder, service: Callable[[CatalogHarness], Any]) -> Builder:
    """A service composed purely over other interfaces, on either backing."""
    def build(tmp: Path) -> tuple[Any, ...]:
        catalog = builder(tmp)
        return catalog, service(catalog)

    return build


def _grouped(catalog: CatalogHarness) -> ProductionGroupReview:
    return ProductionGroupReview(catalog.review)


def _sampler(catalog: CatalogHarness) -> ProductionAuditSampler:
    return ProductionAuditSampler(catalog.intake, catalog.review)


def _projector(catalog: CatalogHarness) -> ProductionProjector:
    return ProductionProjector(catalog.cases, catalog.intake, catalog.review)


PROJECTION_IMPLEMENTATIONS = {
    "mock": _over(_mock_catalog, _projector), "production": _over(_production_catalog, _projector)
}
GROUPED_IMPLEMENTATIONS = {"mock": _over(_mock_catalog, _grouped), "production": _over(_production_catalog, _grouped)}
AUDIT_IMPLEMENTATIONS = {"mock": _over(_mock_catalog, _sampler), "production": _over(_production_catalog, _sampler)}
CLASSES_IMPLEMENTATIONS: dict[str, Builder] = {"mock": _mock_classes, "production": _production_classes}


@pytest.fixture(params=DOCKET_WORKER_IMPLEMENTATIONS, ids=DOCKET_WORKER_IMPLEMENTATIONS)
def docket_worker_builder(request):
    return DOCKET_WORKER_IMPLEMENTATIONS[request.param]


def _feature_fixture(name: str, table: dict[str, Builder]):
    @pytest.fixture(name=name, params=list(table), ids=list(table))
    def fixture(request: pytest.FixtureRequest, tmp_path: Path) -> Any:
        return table[request.param](tmp_path)

    return fixture


case_services = _feature_fixture("case_services", CASE_IMPLEMENTATIONS)
ledger_services = _feature_fixture("ledger_services", LEDGER_IMPLEMENTATIONS)
editor_services = _feature_fixture("editor_services", EDITOR_IMPLEMENTATIONS)
grouped_services = _feature_fixture("grouped_services", GROUPED_IMPLEMENTATIONS)
audit_services = _feature_fixture("audit_services", AUDIT_IMPLEMENTATIONS)
projection_services = _feature_fixture("projection_services", PROJECTION_IMPLEMENTATIONS)
intake_services = _feature_fixture("intake_services", INTAKE_IMPLEMENTATIONS)
normalize_services = _feature_fixture("normalize_services", NORMALIZE_IMPLEMENTATIONS)
catalog = _feature_fixture("catalog", CATALOG_IMPLEMENTATIONS)
docket_services = _feature_fixture("docket_services", DOCKET_IMPLEMENTATIONS)
mail_services = _feature_fixture("mail_services", MAIL_IMPLEMENTATIONS)
notify_services = _feature_fixture("notify_services", NOTIFY_IMPLEMENTATIONS)
forms_services = _feature_fixture("forms_services", FORMS_IMPLEMENTATIONS)
schedule_services = _feature_fixture("schedule_services", SCHEDULE_IMPLEMENTATIONS)
diagnostics_services = _feature_fixture("diagnostics_services", DIAGNOSTICS_IMPLEMENTATIONS)
classes_services = _feature_fixture("classes_services", CLASSES_IMPLEMENTATIONS)
