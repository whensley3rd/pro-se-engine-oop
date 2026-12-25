"""Container tests: the two builders and the notifying scheduler decorator.

``build_production`` is exercised against a temporary database only; none
of the production constructors opens a browser, a socket or a mailbox, so
these tests run anywhere. The decorator is driven through the mocks, with
the portal and outbox controllers the contract tests use.
"""

from __future__ import annotations

import dataclasses
import logging
import tkinter as tk
from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from contracts import (
    LEDGER_FILENAME,
    Classifier,
    DocketScheduler,
    DocketSearcher,
    FormsDownloader,
    LogAction,
    MailImporter,
    MatchStatus,
    Normalizer,
    NotificationSettings,
    Notifier,
    PartyRole,
    PromotionOverrides,
    ProposalReview,
    Resolution,
    RuleAuthoring,
    RunStatus,
    ScheduleAbortedError,
    ScheduledRunStatus,
    ScheduleSettings,
    SearchMode,
    SearchParams,
    SetupChecker,
    SourceContext,
)
from src.container import Services, build_mock, build_production
from src.container.notifying import _NotifyingScheduler
from src.features import ProductionDocketScheduler
from src.ui.main_window import MainWindow
from src.testing.mocks import (
    MockAuthenticator,
    MockCaseRegistry,
    MockClock,
    MockDocketScheduler,
    MockDocketSearcher,
    MockNotifier,
    MockOutbox,
    MockPortal,
)
from tests.catalog_helpers import FILLED

CASE_NUMBER = "20CVD006144-590"
CONFIGURED = NotificationSettings(smtp_user="me@example.com", recipients=("me@example.com",))
FIVE_MINUTES = ScheduleSettings(enabled=True, min_interval_minutes=5, max_interval_minutes=5)


# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #


def test_build_mock_leaves_nothing_none():
    services = build_mock()
    missing = [f.name for f in dataclasses.fields(Services) if getattr(services, f.name) is None]
    assert missing == []
    assert isinstance(services.scheduler, _NotifyingScheduler), "the demo notifies like production will"
    assert isinstance(services.rule_authoring, RuleAuthoring)


def test_entry_point_injects_notifier(monkeypatch):
    import main

    services = build_mock()
    received = {}

    class Window:
        def __init__(self, **kwargs):
            received.update(kwargs)

        def start(self):
            received["started"] = True

    monkeypatch.setattr(main, "build_mock", lambda: services)
    monkeypatch.setattr(main, "MainWindow", Window)
    main.main(["--mock"])
    assert received["notifier"] is services.notifier
    assert received["classes"] is services.classes
    assert received["filing"] is services.filing
    assert received["started"]


def _production(tmp_path: Path) -> Services:
    return build_production(
        tmp_path / "app.db",
        workspace_root=tmp_path / "workspace",
        cdp_url="http://127.0.0.1:9",  # nothing listens; construction must not care
        token_path=tmp_path / "gmail_token.json",
    )


def test_build_production_wires_all_services(tmp_path: Path):
    services = _production(tmp_path)
    assert isinstance(services.normalizer, Normalizer)
    assert isinstance(services.docket, DocketSearcher)
    assert isinstance(services.mail, MailImporter)
    assert isinstance(services.notifier, Notifier)
    assert isinstance(services.classifier, Classifier)
    assert isinstance(services.rule_authoring, RuleAuthoring)
    assert isinstance(services.review, ProposalReview)
    assert isinstance(services.scheduler, DocketScheduler)
    assert isinstance(services.forms, FormsDownloader)
    assert isinstance(services.setup, SetupChecker)
    assert (tmp_path / "app.db").is_file()
    assert not (tmp_path / "workspace").exists(), "the workspace is created per case, not at start-up"
    assert not (tmp_path / "gmail_token.json").exists(), "no OAuth flow at start-up"


def test_build_production_leaves_nothing_none_and_notifies(tmp_path: Path):
    services = _production(tmp_path)
    unwired = {f.name for f in dataclasses.fields(Services) if getattr(services, f.name) is None}
    assert unwired == set()
    assert isinstance(services.scheduler, _NotifyingScheduler)
    assert isinstance(services.scheduler._inner, ProductionDocketScheduler)
    assert services.scheduler._searcher is services.docket
    assert services.scheduler._notifier is services.notifier


def test_production_services_log_in_and_share_one_database(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, "20-CVD-6144-590")
    assert services.docket.searches(session, case.id) == []
    assert services.mail.imported(session, case.id) == []
    assert services.normalizer.manifest(session, case.id) == []
    assert services.notifier.settings(session) == NotificationSettings()
    assert services.scheduler.history(session, case.id) == []
    assert services.review.inventory(session, case.id) == []
    services.cases.update_settings(session, case.id, FILLED)
    run = services.classifier.start(session, case.id)
    assert services.classifier.step(session, run.run_id).run.status is RunStatus.COMPLETE


def test_case_settings_ui_persists_and_unblocks_production_classifier(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, CASE_NUMBER)
    workspace = str(tmp_path / "custom workspace")
    services.cases.update_settings(
        session, case.id, dataclasses.replace(services.cases.settings(session, case.id), workspace_path=workspace),
    )
    expected = dataclasses.replace(
        FILLED, confidence_threshold=0.92, ocr_empty_text_threshold=20, ocr_low_text_threshold=400,
        ocr_low_text_per_page_threshold=90, first_pages_ocr_window=4,
        original_ledger_path=str(tmp_path / "original ledger.xlsx"),
        working_ledger_path=str(tmp_path / "working ledger.xlsx"), workspace_path=workspace,
    )
    try:
        win = MainWindow(
            services.authenticator, services.cases, services.intake, classifier=services.classifier, session=session,
        )
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    try:
        win._root.withdraw()
        win._classify_screen._on_start()
        assert "plaintiff_name" in win._status.get()
        assert services.classifier.runs(session, case.id) == []
        for name, field in win._settings_screen._fields.items():
            field.set(str(getattr(expected, name)))
        win._settings_screen._on_save()
        assert win._status.get() == "Case settings saved."
        assert services.cases.settings(session, case.id) == expected
        win._classify_screen._on_start()
        assert len(services.classifier.runs(session, case.id)) == 1
    finally:
        win.destroy()

    reopened = _production(tmp_path)
    session = reopened.authenticator.login("alice", "correct horse")
    win = MainWindow(reopened.authenticator, reopened.cases, reopened.intake, session=session)
    try:
        win._root.withdraw()
        assert win.case_id == case.id
        assert reopened.cases.settings(session, case.id) == expected
        for name, field in win._settings_screen._fields.items():
            assert field.get() == str(getattr(expected, name))
    finally:
        win.destroy()


def test_production_catalog_shares_intake_proposals_and_persistent_inventory(tmp_path: Path, monkeypatch):
    # Launching outside the repo must still find the starter registry and vocabulary.
    monkeypatch.chdir(tmp_path)
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, CASE_NUMBER)
    services.cases.update_settings(session, case.id, FILLED)
    source = tmp_path / "originals"
    source.mkdir()
    original = source / "unknown.txt"
    original.write_text("An unfamiliar document for human review.\n", encoding="utf-8")
    services.intake.intake(session, case.id, str(source), SourceContext.LOCAL_DISK)
    (record,) = services.intake.files(session, case.id)
    run = services.classifier.start(session, case.id)
    result = services.classifier.step(session, run.run_id)
    assert result.run.status is RunStatus.PAUSED
    assert result.pause.file_id == record.file_id
    assert services.review.inventory(session, case.id) == []
    result = services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    assert result.run.status is RunStatus.COMPLETE
    (proposal,) = services.review.proposals(session, case.id)
    assert proposal.file_id == record.file_id and proposal.match_status is MatchStatus.UNKNOWN
    doc = services.review.promote(
        session, case.id, proposal.proposal_id, "alice",
        overrides=PromotionOverrides(doc_type="bank_statement"),
    )
    assert doc.parent_file_id == record.file_id and doc.content_hash == record.sha256
    assert any(e.action is LogAction.PROMOTE for e in services.review.decision_log(session, case.id))
    assert original.read_text(encoding="utf-8") == "An unfamiliar document for human review.\n"

    reopened = _production(tmp_path)
    again = reopened.authenticator.login("alice", "correct horse")
    assert reopened.review.inventory(again, case.id) == [doc]


@pytest.mark.parametrize("resolution", list(Resolution))
def test_production_paused_run_can_be_resolved_after_restart(tmp_path: Path, resolution: Resolution):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, CASE_NUMBER)
    services.cases.update_settings(session, case.id, FILLED)
    source = tmp_path / "originals"
    source.mkdir()
    for name in ("first.txt", "second.txt"):
        (source / name).write_text("Unfamiliar text for human review.\n", encoding="utf-8")
    services.intake.intake(session, case.id, str(source), SourceContext.LOCAL_DISK)
    run = services.classifier.start(session, case.id)
    services.classifier.step(session, run.run_id)
    before = services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    proposals = services.review.proposals(session, case.id, status=None)

    reopened = _production(tmp_path)
    again = reopened.authenticator.login("alice", "correct horse")
    for _ in range(2):
        assert reopened.classifier.pending_pause(again, run.run_id) == before.pause
    assert reopened.classifier.runs(again, case.id) == [before.run]
    assert reopened.review.proposals(again, case.id, status=None) == proposals

    result = reopened.classifier.resolve(again, run.run_id, resolution)
    if resolution is Resolution.SKIP:
        assert result.run.status is RunStatus.COMPLETE
        assert result.run.processed == 2
    elif resolution is Resolution.RELOAD:
        assert result.run.status is RunStatus.PAUSED
        assert result.pause == before.pause
    else:
        assert result.run.status is RunStatus.ABORTED
        resumed = reopened.classifier.resume(again, run.run_id)
        assert resumed.run.status is RunStatus.PAUSED
        assert resumed.pause == before.pause
    assert reopened.review.proposals(again, case.id, status=None)[:len(proposals)] == proposals


@pytest.mark.parametrize("custom_log", [False, True])
def test_production_setup_reads_the_application_log(tmp_path: Path, custom_log: bool):
    log_path = tmp_path / ("custom.log" if custom_log else "debug.log")
    log_path.write_text("production startup\n", encoding="utf-8")
    services = build_production(
        tmp_path / "app.db", workspace_root=tmp_path / "workspace",
        cdp_url="http://127.0.0.1:9", token_path=tmp_path / "gmail_token.json",
        **({"log_path": log_path} if custom_log else {}),
    )
    diagnostics = services.setup.diagnostics()
    assert diagnostics.log_path == str(log_path)
    assert diagnostics.log_tail == ("production startup",)


def test_production_window_shows_all_tabs(tmp_path: Path):
    services = _production(tmp_path)
    try:
        win = MainWindow(
            authenticator=services.authenticator,
            cases=services.cases,
            intake=services.intake,
            normalizer=services.normalizer,
            classifier=services.classifier,
            review=services.review,
            docket=services.docket,
            mail=services.mail,
            scheduler=services.scheduler,
            forms=services.forms,
            setup=services.setup,
            notifier=services.notifier,
            classes=services.classes,
            filing=services.filing,
            ledger=services.ledger,
            vocabulary=services.vocabulary,
            rules=services.rules,
            editor=services.editor,
            grouped=services.grouped,
            audit=services.audit,
            projector=services.projector,
        )
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk unavailable: {exc}")
    try:
        win._root.withdraw()
        assert [win._tabs.tab(t, "text") for t in win._tabs.tabs()] == [
            "Intake", "Normalize", "Classify", "Review", "Filing", "Groups", "Catalog setup", "Ledger", "Recatalog", "Audit", "Projection", "Docket", "Mail", "Schedule", "Forms", "Setup",
            "Notifications", "Case settings",
        ]
        assert win._notify_screen._notifier is services.notifier
    finally:
        win.destroy()


# --------------------------------------------------------------------------- #
# The notifying scheduler
# --------------------------------------------------------------------------- #


@dataclasses.dataclass
class Rig:
    scheduler: _NotifyingScheduler
    inner: MockDocketScheduler
    searcher: MockDocketSearcher
    notifier: MockNotifier
    outbox: MockOutbox
    portal: MockPortal
    clock: MockClock
    session: object
    case_id: int


@pytest.fixture
def rig() -> Rig:
    auth = MockAuthenticator(seed_demo=False)
    cases = MockCaseRegistry(auth)
    portal = MockPortal()
    searcher = MockDocketSearcher(auth, cases, portal)
    clock = MockClock()
    inner = MockDocketScheduler(auth, cases, searcher, clock)
    outbox = MockOutbox()
    notifier = MockNotifier(auth, outbox)
    scheduler = _NotifyingScheduler(inner, searcher, notifier)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-6144-590")
    portal.publish(CASE_NUMBER, style="HENSLEY V. CIONE", status="Pending", filed_date=date(2020, 5, 1),
                   events=(("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020 09:00 AM"),))
    searcher.save_search(session, case.id, "my case", SearchParams(mode=SearchMode.CASE_NUMBER, case_number=CASE_NUMBER))
    searcher.save_search(session, case.id, "by attorney", SearchParams(mode=SearchMode.ATTORNEY, bar_number="12345"),
                         "WHITE WESLEY STEVEN", PartyRole.OPPOSING_COUNSEL)
    return Rig(scheduler, inner, searcher, notifier, outbox, portal, clock, session, case.id)


def test_delegates_state_configure_and_history(rig: Rig):
    s, c = rig.session, rig.case_id
    assert rig.scheduler.state(s, c) == rig.inner.state(s, c)
    configured = rig.scheduler.configure(s, c, FIVE_MINUTES)
    assert configured == rig.inner.state(s, c) and configured.settings == FIVE_MINUTES
    assert rig.scheduler.history(s, c) == rig.inner.history(s, c) == []


def test_baseline_batch_has_no_changes_and_sends_nothing(rig: Rig):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    run = rig.scheduler.run_now(rig.session, rig.case_id)
    assert run.status is ScheduledRunStatus.COMPLETE and run.changes_found == 0
    assert rig.outbox.sent == []
    assert rig.inner.history(rig.session, rig.case_id) == [run]


def test_changes_found_by_run_now_are_sent_once(rig: Rig):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    rig.scheduler.run_now(rig.session, rig.case_id)
    rig.portal.update(CASE_NUMBER, status="Disposed")
    run = rig.scheduler.run_now(rig.session, rig.case_id)
    assert run.changes_found >= 1
    assert len(rig.outbox.sent) == 1
    recipients, subject, body = rig.outbox.sent[0]
    assert recipients == CONFIGURED.recipients
    assert CASE_NUMBER in subject and "Disposed" in body
    expected = sum(len(rig.searcher.changes(rig.session, rig.case_id, r)) for r in run.run_ids)
    assert f"{expected} change(s)" in subject, "every run in the batch is covered by the one message"

    again = rig.scheduler.run_now(rig.session, rig.case_id)
    assert again.changes_found == 0 and len(rig.outbox.sent) == 1, "nothing new, nothing sent"


def test_run_due_sends_only_when_a_batch_ran(rig: Rig):
    s, c = rig.session, rig.case_id
    rig.notifier.configure(s, CONFIGURED, password="hunter22")
    rig.scheduler.configure(s, c, FIVE_MINUTES)
    assert rig.scheduler.run_due(s, c) is None, "not due yet"
    rig.clock.advance(5)
    baseline = rig.scheduler.run_due(s, c)
    assert baseline is not None and rig.outbox.sent == []
    rig.portal.update(CASE_NUMBER, status="Disposed")
    assert rig.scheduler.run_due(s, c) is None and rig.outbox.sent == []
    rig.clock.advance(5)
    run = rig.scheduler.run_due(s, c)
    assert run is not None and run.changes_found >= 1
    assert len(rig.outbox.sent) == 1


def _batch_with_changes(rig: Rig) -> None:
    rig.scheduler.run_now(rig.session, rig.case_id)
    rig.portal.update(CASE_NUMBER, status="Disposed")


def test_unconfigured_notifier_is_logged_and_the_batch_still_returns(rig: Rig, caplog: pytest.LogCaptureFixture):
    _batch_with_changes(rig)
    with caplog.at_level(logging.WARNING, logger="src.container.notifying"):
        run = rig.scheduler.run_now(rig.session, rig.case_id)
    assert run.changes_found >= 1 and rig.outbox.sent == []
    assert rig.inner.history(rig.session, rig.case_id)[0] == run
    (record,) = [r for r in caplog.records if r.name == "src.container.notifying"]
    assert record.levelno == logging.WARNING and "NotConfiguredError" in record.getMessage()


def test_delivery_failure_is_logged_and_the_batch_still_returns(rig: Rig, caplog: pytest.LogCaptureFixture):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    _batch_with_changes(rig)
    rig.outbox.offline = True
    with caplog.at_level(logging.WARNING, logger="src.container.notifying"):
        run = rig.scheduler.run_now(rig.session, rig.case_id)
    assert run.status is ScheduledRunStatus.COMPLETE and run.changes_found >= 1
    assert rig.outbox.sent == []
    assert any("DeliveryError" in r.getMessage() for r in caplog.records)


def test_missing_master_key_is_logged_and_the_batch_still_returns(rig: Rig, caplog: pytest.LogCaptureFixture):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    _batch_with_changes(rig)
    rig.outbox.master_key_present = False
    with caplog.at_level(logging.WARNING, logger="src.container.notifying"):
        run = rig.scheduler.run_now(rig.session, rig.case_id)
    assert run.changes_found >= 1 and rig.outbox.sent == []
    assert any("MasterKeyMissingError" in r.getMessage() for r in caplog.records)


def test_log_line_never_carries_settings_or_recipients(rig: Rig, caplog: pytest.LogCaptureFixture):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    _batch_with_changes(rig)
    rig.outbox.offline = True
    with caplog.at_level(logging.WARNING, logger="src.container.notifying"):
        rig.scheduler.run_now(rig.session, rig.case_id)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "hunter22" not in text and "me@example.com" not in text


def test_aborted_batch_propagates_without_a_notification(rig: Rig):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    _batch_with_changes(rig)
    with pytest.raises(ScheduleAbortedError):
        rig.scheduler.run_now(rig.session, rig.case_id, stop=lambda: True)
    assert rig.outbox.sent == []
    assert rig.inner.history(rig.session, rig.case_id)[0].status is ScheduledRunStatus.ABORTED


def test_partial_batch_sends_the_changes_of_the_runs_that_completed(rig: Rig):
    rig.notifier.configure(rig.session, CONFIGURED, password="hunter22")
    rig.portal.publish("21CVD000001-590", style="OTHER V. CASE", status="Pending")
    _batch_with_changes(rig)
    rig.portal.failing.add("21CVD000001-590")  # only the attorney search lists this case
    run = rig.scheduler.run_now(rig.session, rig.case_id)
    assert run.status is ScheduledRunStatus.PARTIAL and run.searches_failed == 1
    assert run.changes_found >= 1 and len(rig.outbox.sent) == 1


def test_filing_tab_creates_folders_and_files_a_document(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, "20-CVD-6144-590")
    services.cases.update_settings(session, case.id, FILLED)
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "note.txt").write_text("nothing matches this\n", encoding="utf-8")
    services.intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    run = services.classifier.start(session, case.id)
    services.classifier.step(session, run.run_id)
    services.classifier.resolve(session, run.run_id, Resolution.SKIP)
    proposal = services.review.proposals(session, case.id)[0]
    doc = services.review.promote(
        session, case.id, proposal.proposal_id, "alice", overrides=PromotionOverrides(doc_type="bank_statement")
    )
    staging = tmp_path / "staging"
    staging.mkdir()
    try:
        win = MainWindow(
            authenticator=services.authenticator, cases=services.cases, intake=services.intake,
            review=services.review, classes=services.classes, filing=services.filing, session=session,
        )
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk unavailable: {exc}")
    try:
        win._root.withdraw()
        screen = win._filing_screen
        screen.refresh()
        assert len(screen._classes.rows()) == 79

        screen._dest.set(str(staging))
        screen._on_create_tree()
        assert (staging / "05_EVIDENCE" / "03_BANKING" / "Accounts").is_dir()
        assert "79 created" in win._status.get()

        screen._classes.select_where(lambda c: c.class_id == "C050301")
        screen._doc_id.set(doc.doc_id)
        screen._reason.set("bank statement")
        screen._on_assign()
        assert screen._records.rows()[0][:2] == (doc.doc_id, "C050301"), win._status.get()

        screen._doc_id.set(doc.doc_id)
        screen._reason.set("again")
        screen._on_assign()
        assert "does not already have" in win._status.get()
    finally:
        win.destroy()


def test_a_paused_run_reads_excel_edits_before_it_goes_on(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, "20-CVD-6144-590")
    original = tmp_path / "original.xlsx"
    Workbook().save(original)
    services.cases.update_settings(session, case.id, dataclasses.replace(
        FILLED, original_ledger_path=str(original), working_ledger_path=str(tmp_path / "out")
    ))
    originals = tmp_path / "originals"
    originals.mkdir()
    (originals / "note.txt").write_text("nothing matches this\n", encoding="utf-8")
    services.intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    run = services.classifier.start(session, case.id)
    services.classifier.step(session, run.run_id)
    working = tmp_path / "out" / LEDGER_FILENAME
    book = load_workbook(working)
    sheet = book["Settings"]
    for row in sheet.iter_rows():
        if row[0].value == "judge_name":
            row[1].value = "Edited In Excel"
    book.save(working)
    services.classifier.resolve(session, run.run_id, Resolution.RELOAD)
    assert services.cases.settings(session, case.id).judge_name == "Edited In Excel"
