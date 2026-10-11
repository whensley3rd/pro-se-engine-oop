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

from contracts import (
    DocketSearcher,
    MailImporter,
    Normalizer,
    NotificationSettings,
    Notifier,
    PartyRole,
    ScheduleAbortedError,
    ScheduledRunStatus,
    ScheduleSettings,
    SearchMode,
    SearchParams,
)
from src.container import Services, build_mock, build_production
from src.container.notifying import _NotifyingScheduler
from src.ui.main_window import MainWindow
from src.ui.mocks import (
    MockAuthenticator,
    MockCaseRegistry,
    MockClock,
    MockDocketScheduler,
    MockDocketSearcher,
    MockNotifier,
    MockOutbox,
    MockPortal,
)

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


def _production(tmp_path: Path) -> Services:
    return build_production(
        tmp_path / "app.db",
        workspace_root=tmp_path / "workspace",
        cdp_url="http://127.0.0.1:9",  # nothing listens; construction must not care
        token_path=tmp_path / "gmail_token.json",
    )


def test_build_production_wires_the_four_new_services(tmp_path: Path):
    services = _production(tmp_path)
    assert isinstance(services.normalizer, Normalizer)
    assert isinstance(services.docket, DocketSearcher)
    assert isinstance(services.mail, MailImporter)
    assert isinstance(services.notifier, Notifier)
    assert (tmp_path / "app.db").is_file()
    assert not (tmp_path / "workspace").exists(), "the workspace is created per case, not at start-up"
    assert not (tmp_path / "gmail_token.json").exists(), "no OAuth flow at start-up"


def test_build_production_leaves_unimplemented_services_none(tmp_path: Path):
    services = _production(tmp_path)
    unwired = {f.name for f in dataclasses.fields(Services) if getattr(services, f.name) is None}
    assert unwired == {"classifier", "review", "scheduler", "forms", "setup"}


def test_production_services_log_in_and_share_one_database(tmp_path: Path):
    services = _production(tmp_path)
    services.authenticator.register("alice", "correct horse")
    session = services.authenticator.login("alice", "correct horse")
    case = services.cases.create_case(session, "20-CVD-6144-590")
    assert services.docket.searches(session, case.id) == []
    assert services.mail.imported(session, case.id) == []
    assert services.normalizer.manifest(session, case.id) == []
    assert services.notifier.settings(session) == NotificationSettings()


def test_production_window_shows_only_wired_tabs(tmp_path: Path):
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
        )
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk unavailable: {exc}")
    try:
        win._root.withdraw()
        assert [win._tabs.tab(t, "text") for t in win._tabs.tabs()] == ["Intake", "Normalize", "Docket", "Mail"]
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
