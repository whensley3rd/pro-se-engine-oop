"""UI tests: error translation, window smoke tests and one flow per screen.

The window tests drive handlers directly instead of running ``mainloop``.
Modal dialogs (the pause dialog, confirmations, the CAPTCHA prompt) are
patched out so nothing blocks. They are skipped where no display is
available (headless CI).
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from contracts import (
    CheckId,
    FormsListing,
    InvalidScheduleError,
    UnknownCountyError,
    AppError,
    CaseAlreadyExistsError,
    CaseRegistry,
    CaseSettings,
    InvalidCaseNumberError,
    InvalidCredentialsError,
    InvalidRuleError,
    InvalidSearchError,
    IncompleteCollectionError,
    Medium,
    MissingTemplateVariablesError,
    NotificationSettings,
    OcrQualityStatus,
    PausePayload,
    PauseReason,
    PartyRole,
    SearchMode,
    Resolution,
    RootNotFoundError,
    StorageError,
    RuleDiagnostic,
    RunStartError,
    RunStatus,
    SessionExpiredError,
    ToolUnavailableError,
)
from src.ui.screens.catalog_setup import CatalogSetupScreen
from src.ui.errors import describe_error
from src.ui.main_window import MainWindow
from src.testing.mocks import (
    DEMO_PASSWORD,
    DEMO_USERNAME,
    MockAuthenticator,
    MockCaseRegistry,
    MockClock,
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
from src.ui.pause_dialog import PauseDialog
from src.ui.screens.classify import ClassifyScreen
from src.ui.screens.docket import _parse_search_date
from tests.catalog_helpers import FILLED


@pytest.mark.parametrize(
    "exc,fragment",
    [
        (InvalidCredentialsError(), "incorrect"),
        (SessionExpiredError(), "expired"),
        (InvalidCaseNumberError(), "case number"),
        (CaseAlreadyExistsError(), "already exists"),
        (RootNotFoundError(), "folder"),
        (ToolUnavailableError("tesseract"), "tesseract"),
        (MissingTemplateVariablesError(("judge_name",)), "judge_name"),
        (RunStartError(("registry: broken",)), "registry: broken"),
        (InvalidRuleError(("R1: no anchor",)), "R1: no anchor"),
        (UnknownCountyError("Narnia"), "Narnia"),
        (InvalidScheduleError(), "at least 5"),
        (InvalidSearchError("bar_number"), "needs a bar number"),
        (InvalidSearchError("first_name"), "needs a first name"),
        (InvalidSearchError("last_name"), "needs a last name"),
        (InvalidSearchError("status"), "Case status"),
        (InvalidSearchError("filing_date_order"), "Filed-from"),
        (InvalidSearchError("dob_order"), "Birth-date-from"),
        (InvalidSearchError("dob_mode"), "Birth-date filters"),
        (IncompleteCollectionError("Grid", 2, "navigation_timeout"), "Collection incomplete"),
        (AppError(), "Something went wrong"),
        (ValueError("x"), "Unexpected"),
        (RuntimeError("x"), "Unexpected"),
    ],
)
def test_describe_error(exc, fragment):
    assert fragment in describe_error(exc)


@dataclass
class Harness:
    window: MainWindow
    cases: CaseRegistry
    portal: MockPortal
    mailbox: MockMailbox
    site: MockFormsSite
    env: MockEnv
    clock: MockClock
    tmp: Path


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    auth = MockAuthenticator()
    cases = MockCaseRegistry(auth)
    intake = MockFileIntake(auth, cases)
    _registry, _vocabulary, _rules, classifier, review = build_mock_catalog(auth, cases, intake)
    portal = MockPortal()
    mailbox = MockMailbox(credentials_path=str(tmp_path / "mock-credentials.json"))
    docket = MockDocketSearcher(auth, cases, portal)
    site = MockFormsSite()
    env = MockEnv(log_path=str(tmp_path / "debug.log"), database_path=str(tmp_path / "app.db"))
    clock = MockClock()
    try:
        win = MainWindow(
            authenticator=auth,
            cases=cases,
            intake=intake,
            normalizer=MockNormalizer(auth, cases, tmp_path / "workspace"),
            classifier=classifier,
            review=review,
            docket=docket,
            mail=MockMailImporter(auth, cases, mailbox),
            scheduler=MockDocketScheduler(auth, cases, docket, clock),
            forms=MockFormsDownloader(auth, cases, site),
            setup=MockSetupChecker(env),
            notifier=MockNotifier(auth, MockOutbox()),
        )
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk unavailable: {exc}")
    win._root.withdraw()
    yield Harness(win, cases, portal, mailbox, site, env, clock, tmp_path)
    win.destroy()


@pytest.fixture
def window(harness: Harness) -> MainWindow:
    return harness.window


def _login(window: MainWindow) -> None:
    window._username.insert(0, DEMO_USERNAME)
    window._password.insert(0, DEMO_PASSWORD)
    window._on_login()
    assert window._session is not None


def _new_case(window: MainWindow, number: str = "20-CVD-6144-590") -> None:
    window._new_case.insert(0, number)
    window._on_new_case()
    assert window._case_id is not None


def _originals(tmp: Path, **files: str) -> Path:
    root = tmp / "originals"
    root.mkdir(exist_ok=True)
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


def _intake(window: MainWindow, root: Path) -> None:
    screen = window._intake_screen
    screen._folder.delete(0, "end")
    screen._folder.insert(0, str(root))
    screen._on_intake()


# --------------------------------------------------------------------------- #
# Login and cases
# --------------------------------------------------------------------------- #


def test_login_logout_flow(window):
    _login(window)
    assert "Welcome" in window._status.get()
    assert [window._tabs.tab(t, "text") for t in window._tabs.tabs()] == [
        "Intake", "Normalize", "Classify", "Review", "Docket", "Mail", "Schedule", "Forms", "Setup", "Notifications",
        "Case settings",
    ]
    window._on_logout()
    assert window._session is None


def test_window_started_with_a_session_skips_the_login_screen():
    auth = MockAuthenticator()
    cases = MockCaseRegistry(auth)
    session = auth.login(DEMO_USERNAME, DEMO_PASSWORD)
    try:
        win = MainWindow(authenticator=auth, cases=cases, intake=MockFileIntake(auth, cases), session=session)
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk unavailable: {exc}")
    win._root.withdraw()
    try:
        assert win._session == session
        assert "Welcome" in win._status.get()
        assert not win._login_frame.winfo_manager()
        win._on_logout()
        assert win._session is None and win._login_frame.winfo_manager()
    finally:
        win.destroy()


def test_bad_login_stays_on_login_screen(window):
    window._username.insert(0, DEMO_USERNAME)
    window._password.insert(0, "wrong")
    window._on_login()
    assert window._session is None
    assert "incorrect" in window._status.get()


def test_notification_settings_save_keep_clear_and_test_without_a_case(window, monkeypatch):
    _login(window)
    assert window.case_id is None
    screen = window._notify_screen
    notifier = screen._notifier
    calls = []
    configure = notifier.configure

    def record(session, settings, **kwargs):
        calls.append(kwargs.get("password"))
        return configure(session, settings, **kwargs)

    monkeypatch.setattr(notifier, "configure", record)
    screen._host.set("smtp.example.com")
    screen._port.set("465")
    screen._user.set("me@example.com")
    screen._recipients.set("one@example.com, two@example.com")
    screen._password.set(" test password ")
    assert screen._password.entry.cget("show") == "*"
    screen._on_configure()
    assert calls == [" test password "]
    assert notifier.settings(window.session) == NotificationSettings(
        smtp_host="smtp.example.com", smtp_port=465, smtp_user="me@example.com",
        recipients=("one@example.com", "two@example.com"), has_password=True,
    )
    assert screen._password.entry.get() == ""
    assert screen._has_password.cget("text") == "Password stored."
    screen.refresh()
    assert screen._password.entry.get() == ""
    screen._on_configure()
    assert calls == [" test password ", None]
    assert notifier.settings(window.session).has_password
    screen._on_send_test()
    assert "Test notification sent to one@example.com, two@example.com" in window._status.get()
    assert len(notifier._outbox.sent) == 1
    screen._clear_password.set(True)
    screen._on_configure()
    assert calls[-1] == ""
    assert not notifier.settings(window.session).has_password
    assert screen._has_password.cget("text") == "No password stored."


@pytest.mark.parametrize("failure", ["not_configured", "delivery", "master_key"])
def test_notification_test_errors_are_displayed(window, failure):
    _login(window)
    screen = window._notify_screen
    notifier = screen._notifier
    if failure != "not_configured":
        notifier.configure(
            window.session, NotificationSettings(smtp_user="me@example.com", recipients=("me@example.com",)),
            "test-only",
        )
    if failure == "delivery":
        notifier._outbox.offline = True
    elif failure == "master_key":
        notifier._outbox.master_key_present = False
    screen._on_send_test()
    fragment = {"not_configured": "SMTP", "delivery": "could not be delivered", "master_key": "master key"}[failure]
    assert fragment in window._status.get()
    assert notifier._outbox.sent == []


@pytest.mark.parametrize("port,recipients", [("invalid", "me@example.com"), ("0", "me@example.com"), ("587", "invalid")])
def test_invalid_notification_settings_are_not_saved(window, port, recipients):
    _login(window)
    screen = window._notify_screen
    before = screen._notifier.settings(window.session)
    screen._port.set(port)
    screen._recipients.set(recipients)
    screen._on_configure()
    assert screen._notifier.settings(window.session) == before
    assert "saved" not in window._status.get()


def test_notification_save_missing_key_clears_password_and_displays_error(window):
    _login(window)
    screen = window._notify_screen
    screen._notifier._outbox.master_key_present = False
    screen._password.set("test-only")
    screen._on_configure()
    assert "master key" in window._status.get()
    assert screen._password.entry.get() == ""


def test_selecting_a_tab_refreshes_it_once(window):
    _login(window)
    _new_case(window)
    calls: list[str] = []
    window._review_screen.refresh = lambda: calls.append("review")
    window._docket_screen.refresh = lambda: calls.append("docket")
    window._tabs.select(window._review_screen)
    window._root.update()
    window._tabs.select(window._docket_screen)
    window._root.update()
    assert calls == ["review", "docket"]


def test_optional_services_hide_their_tabs():
    auth = MockAuthenticator()
    cases = MockCaseRegistry(auth)
    try:
        win = MainWindow(authenticator=auth, cases=cases, intake=MockFileIntake(auth, cases))
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    try:
        assert [win._tabs.tab(t, "text") for t in win._tabs.tabs()] == ["Intake", "Case settings"]
    finally:
        win.destroy()


# --------------------------------------------------------------------------- #
# Case settings
# --------------------------------------------------------------------------- #


def test_settings_load_defaults_and_placeholders(window):
    _login(window)
    screen = window._settings_screen
    assert screen._save.instate(["disabled"])
    _new_case(window)
    defaults = CaseSettings(case_no="20CVD006144-590")
    for name, field in screen._fields.items():
        assert field.get() == str(getattr(defaults, name))
    for name in ("plaintiff_name", "defendant_name", "plaintiff_counsel", "defendant_counsel", "judge_name"):
        field = screen._fields[name]
        assert field._hint.cget("text") == "First Last"
        assert field._hint.winfo_manager() == "place"
        assert field.get() == ""
        field.set("Jane Doe")
        assert not field._hint.winfo_manager()
        field.clear()
        assert field._hint.winfo_manager() == "place"
    assert not screen._save.instate(["disabled"])


def test_settings_save_calls_contract_once_and_preserves_other_settings(harness, monkeypatch):
    window, cases = harness.window, harness.cases
    _login(window)
    _new_case(window)
    existing = replace(FILLED, workspace_path=str(harness.tmp / "workspace"))
    cases.update_settings(window.session, window.case_id, existing)
    screen = window._settings_screen
    screen.refresh()
    expected = replace(
        existing, plaintiff_name="Jane Doe", defendant_name="John Smith",
        confidence_threshold=0.9, ocr_empty_text_threshold=12, ocr_low_text_threshold=300,
        ocr_low_text_per_page_threshold=80, first_pages_ocr_window=3,
        original_ledger_path=str(harness.tmp / "original ledger.xlsx"),
        working_ledger_path=str(harness.tmp / "working ledger.xlsx"),
    )
    for name, field in screen._fields.items():
        field.set(f" {getattr(expected, name)} ")
    calls = []
    update = cases.update_settings

    def save(session, case_id, settings):
        calls.append((session, case_id, settings))
        return update(session, case_id, settings)

    monkeypatch.setattr(cases, "update_settings", save)
    monkeypatch.setattr(cases, "settings", lambda *_args: pytest.fail("Save must not re-read settings"))
    screen._on_save()
    assert calls == [(window.session, window.case_id, expected)]
    assert screen._settings == expected
    assert screen._fields["plaintiff_name"].get() == "Jane Doe"
    assert window._status.get() == "Case settings saved."


@pytest.mark.parametrize("name,value,fragment", [
    ("confidence_threshold", "bad", "Confidence"),
    ("confidence_threshold", "", "must be a number"),
    ("ocr_empty_text_threshold", "1.5", "must be a whole number"),
    ("ocr_low_text_threshold", "", "must be a whole number"),
    ("ocr_low_text_per_page_threshold", "x", "must be a whole number"),
    ("first_pages_ocr_window", "two", "must be a whole number"),
])
def test_settings_parse_errors_do_not_call_contract(harness, monkeypatch, name, value, fragment):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._settings_screen
    screen._fields[name].set(value)
    monkeypatch.setattr(harness.cases, "update_settings", lambda *_args: pytest.fail("Invalid syntax was saved"))
    screen._on_save()
    assert fragment in window._status.get()
    assert screen._fields[name].get() == value


@pytest.mark.parametrize("name,value", [
    ("confidence_threshold", "-0.1"), ("confidence_threshold", "1.1"),
    ("confidence_threshold", "nan"), ("confidence_threshold", "inf"),
    ("ocr_empty_text_threshold", "-1"), ("ocr_low_text_threshold", "-1"),
    ("ocr_low_text_per_page_threshold", "-1"), ("first_pages_ocr_window", "0"),
])
def test_settings_domain_errors_leave_stored_values_unchanged(harness, name, value):
    window, cases = harness.window, harness.cases
    _login(window)
    _new_case(window)
    before = cases.settings(window.session, window.case_id)
    screen = window._settings_screen
    screen._fields[name].set(value)
    screen._on_save()
    assert "out of range" in window._status.get()
    assert cases.settings(window.session, window.case_id) == before
    assert screen._fields[name].get() == value


def test_settings_follow_case_selection_and_reload(harness):
    window, cases = harness.window, harness.cases
    _login(window)
    _new_case(window)
    first = window.case_id
    cases.update_settings(window.session, first, FILLED)
    _new_case(window, "21-CVD-1234-590")
    screen = window._settings_screen
    assert screen._fields["plaintiff_name"].get() == ""
    assert screen._fields["case_no"].get() == "21CVD001234-590"
    window._case_box.current(0)
    window._on_case_selected()
    assert window.case_id == first
    assert screen._fields["plaintiff_name"].get() == FILLED.plaintiff_name
    screen._fields["plaintiff_name"].set("Unsaved edit")
    screen.refresh()
    assert screen._fields["plaintiff_name"].get() == FILLED.plaintiff_name


def test_settings_require_context_and_clear_after_failed_load(harness, monkeypatch):
    window = harness.window
    screen = window._settings_screen
    screen._on_save()
    assert "Log in first" in window._status.get()
    _login(window)
    screen._on_save()
    assert "Select or create a case" in window._status.get()
    _new_case(window)
    screen._fields["plaintiff_name"].set("Unsaved")

    def expired(*_args):
        raise SessionExpiredError()

    monkeypatch.setattr(harness.cases, "settings", expired)
    screen.refresh()
    assert window.session is None
    assert screen._settings is None
    assert screen._save.instate(["disabled"])
    assert screen._fields["plaintiff_name"].get() == ""


def test_settings_save_failure_keeps_edits_and_reports_error(harness, monkeypatch):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._settings_screen
    screen._fields["plaintiff_name"].set("Jane Doe")

    def unavailable(*_args):
        raise StorageError()

    monkeypatch.setattr(harness.cases, "update_settings", unavailable)
    screen._on_save()
    assert "Could not reach storage" in window._status.get()
    assert screen._fields["plaintiff_name"].get() == "Jane Doe"
    assert harness.cases.settings(window.session, window.case_id).plaintiff_name == ""


def test_settings_cannot_save_values_loaded_for_another_case(harness, monkeypatch):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._settings_screen
    other = harness.cases.create_case(window.session, "21-CVD-1234-590")
    window._case_id = other.id
    monkeypatch.setattr(harness.cases, "update_settings", lambda *_args: pytest.fail("Stale settings were saved"))
    screen._on_save()
    assert "Reload settings" in window._status.get()


def test_settings_saved_through_ui_unblock_classification(harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._settings_screen
    for name, field in screen._fields.items():
        field.set(str(getattr(FILLED, name)))
    screen._fields["judge_name"].set(" ")
    screen._on_save()
    window._classify_screen._on_start()
    assert "judge_name" in window._status.get()
    assert window._classify_screen._runs.rows() == []
    screen._fields["judge_name"].set(FILLED.judge_name)
    screen._on_save()
    window._classify_screen._on_start()
    assert len(window._classify_screen._runs.rows()) == 1


# --------------------------------------------------------------------------- #
# Intake
# --------------------------------------------------------------------------- #


def test_intake_needs_a_case_and_a_folder(window, tmp_path: Path):
    _login(window)
    assert window._case_id is None
    window._intake_screen._on_intake()
    assert "Select or create a case" in window._status.get()

    window._new_case.insert(0, "junk")
    window._on_new_case()
    assert "case number" in window._status.get()
    assert window._case_id is None

    window._new_case.delete(0, "end")  # rejected text is left for the user to fix
    _new_case(window)
    assert window._case_box.get() == "20CVD006144-590"
    window._intake_screen._on_intake()
    assert "Choose the folder" in window._status.get()


def test_intake_flow_populates_inventory(window, tmp_path: Path):
    _login(window)
    _new_case(window)
    root = tmp_path / "originals"
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"hello")
    (root / "sub" / "b.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    screen = window._intake_screen
    _intake(window, root)
    assert "2 new" in window._status.get()
    assert "2 file(s) seen" in screen._batch_summary.cget("text")
    rows = screen._files.rows()
    assert sorted(r[1] for r in rows) == ["a.txt", "b.png"]
    assert {r[3] for r in rows} == {"queued", "deferred"}

    screen._on_intake()
    assert "0 new, 2 already known" in window._status.get()
    assert len(screen._files.rows()) == 2

    _intake(window, tmp_path / "missing")
    assert "folder does not exist" in window._status.get()


def test_expired_session_returns_to_login(window, tmp_path: Path):
    _login(window)
    _new_case(window)
    window._auth.logout(window._session)  # expire behind the UI's back
    _intake(window, tmp_path)
    assert window._session is None
    assert "expired" in window._status.get()


# --------------------------------------------------------------------------- #
# Normalize
# --------------------------------------------------------------------------- #


def test_normalize_flow_fills_the_manifest(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    source = _originals(harness.tmp, **{"notes.txt": "alpha beta\n"})
    screen = window._normalize_screen
    screen._on_normalize()
    assert "Choose the source folder" in window._status.get()

    screen._source.insert(0, str(source))
    screen._on_normalize()
    assert "1 converted" in window._status.get()
    (row,) = screen._manifest.rows()
    assert row[0].endswith("notes.txt") and row[1] == "convert" and row[2].endswith(".pdf")
    assert "Output:" in screen._report.cget("text")

    screen._source.delete(0, "end")
    screen._source.insert(0, str(harness.tmp / "missing"))
    screen._on_normalize()
    assert "source folder does not exist" in window._status.get()


# --------------------------------------------------------------------------- #
# Classify and the pause dialog
# --------------------------------------------------------------------------- #


def _ready_to_classify(harness: Harness, **files: str) -> None:
    window = harness.window
    _login(window)
    _new_case(window)
    harness.cases.update_settings(window.session, window.case_id, FILLED)
    _intake(window, _originals(harness.tmp, **files))


def test_classify_refuses_to_start_without_template_variables(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    _intake(window, _originals(harness.tmp, **{"a.txt": "alpha\n"}))
    window._classify_screen._on_start()
    assert "plaintiff_name" in window._status.get()
    assert window._classify_screen._runs.rows() == []


def test_classify_pauses_and_resolves_only_through_the_dialog(harness: Harness):
    window = harness.window
    _ready_to_classify(harness, **{"f1.txt": "alpha beta\n", "f2.txt": "nothing\n"})
    screen = window._classify_screen
    presented: list[str] = []
    screen._present_pause = lambda: presented.append(screen._pending.file_id)  # the dialog, patched out

    screen._on_step()
    assert "Start a run" in window._status.get()
    screen._on_start()
    assert "started over 2 queued file(s)" in window._status.get()
    assert [r[1] for r in screen._runs.rows()] == ["running"]

    screen._on_step()
    assert presented == ["F000001"], "the first unknown file is shown to the human"
    assert screen._pending is not None and screen._pending.reason is PauseReason.NO_RULE_MATCHED
    assert "paused at F000001" in window._status.get()
    assert [r[1] for r in screen._runs.rows()] == ["paused"]

    screen._on_step()
    assert "does not fit the run's current state" in window._status.get(), "nothing continues by itself"

    screen._on_start()  # a second run; the first one's pause must survive the switch
    assert screen._pending is None and [r[1] for r in screen._runs.rows()] == ["running", "paused"]
    screen._runs.select_where(lambda r: r.run_id == "R0001")
    screen._on_run_selected()
    assert screen._pending is not None and screen._pending.file_id == "F000001"
    screen._on_resolve_pause()
    assert presented == ["F000001", "F000001"], "Resolve pause reopens the dialog for the selected run"

    following = screen._resolve(Resolution.SKIP)
    assert following is not None and following.file_id == "F000002", "the next pause re-renders in place"
    assert screen._resolve(Resolution.SKIP) is None
    assert "complete" in window._status.get()
    assert [r[1] for r in screen._runs.rows()] == ["running", "complete"]
    assert presented == ["F000001", "F000001"], "resolutions never reopen the dialog on their own"

    review = window._review_screen
    review.refresh()  # what selecting the Review tab does
    assert [r[3] for r in review._proposals.rows()] == ["UNKNOWN", "UNKNOWN"]


def test_classify_abort_and_resume(harness: Harness):
    window = harness.window
    _ready_to_classify(harness, **{"f1.txt": "x\n", "f2.txt": "y\n"})
    screen = window._classify_screen
    screen._present_pause = lambda: None
    screen._on_start()
    screen._on_step()
    assert screen._resolve(Resolution.ABORT) is None
    assert "aborted at F000001" in window._status.get()
    screen._on_resume()
    assert "paused at F000001" in window._status.get()


@pytest.mark.parametrize("resolution", list(Resolution))
def test_reopened_classify_screen_fetches_pause_before_resolving(harness: Harness, resolution: Resolution):
    window = harness.window
    _ready_to_classify(harness, **{"f1.txt": "unfamiliar text\n"})
    original = window._classify_screen
    original._present_pause = lambda: None
    original._on_start()
    original._on_step()
    payload = original._pending

    screen = ClassifyScreen(window._tabs, window, original._classifier)
    presented = []
    screen._present_pause = lambda: presented.append(screen._pending)
    screen.refresh()
    screen._runs.select_where(lambda r: r.run_id == original._run_id)
    screen._on_run_selected()
    assert screen._pending is None
    assert presented == [], "reopening never continues or presents a pause automatically"
    screen._on_resolve_pause()
    assert presented == [payload]
    assert screen._pending == payload

    following = screen._resolve(resolution)
    (run,) = screen._classifier.runs(window.session, window.case_id)
    expected = {
        Resolution.SKIP: RunStatus.COMPLETE,
        Resolution.RELOAD: RunStatus.PAUSED,
        Resolution.ABORT: RunStatus.ABORTED,
    }
    assert run.status is expected[resolution]
    assert following == (payload if resolution is Resolution.RELOAD else None)


def _payload(file_id: str = "F000001", reason: PauseReason = PauseReason.NO_RULE_MATCHED) -> PausePayload:
    return PausePayload(
        file_id=file_id,
        original_filename="f1.txt",
        medium=Medium.TEXT_DOC,
        ocr_char_count=11,
        pages=1,
        ocr_quality_status=OcrQualityStatus.NEEDS_REVIEW,
        text_pages=("alpha beta\nline two",),
        diagnostics=(RuleDiagnostic("R1", 1, 2, ("beta",), None),),
        hints=(),
        reason=reason,
        conflicting_rule_ids=(),
        missing_fields=(),
        position=1,
        total=3,
        active_rule_count=1,
    )


def test_pause_dialog_offers_exactly_skip_reload_abort(window):
    chosen: list[Resolution] = []

    def resolve(resolution: Resolution) -> PausePayload | None:
        chosen.append(resolution)
        return None

    dialog = PauseDialog(window._root, _payload(), resolve)
    try:
        assert [b.cget("text") for b in dialog._buttons] == ["Skip", "Reload", "Abort"]
        assert "F000001" in dialog._file.cget("text") and "1 of 3" in dialog._file.cget("text")
        assert "No existing rule matched" in dialog._reason.cget("text")
        assert "   1  alpha beta" in dialog._text.get("1.0", "end")
        assert dialog._diagnostics.rows() == [("R1", "1/2", "beta", "")]
        dialog.choose(Resolution.SKIP)
        assert chosen == [Resolution.SKIP]
        assert not dialog.winfo_exists(), "a resolution that ends the pause closes the dialog"
    finally:
        if dialog.winfo_exists():
            dialog.destroy()


def test_pause_dialog_rerenders_the_next_pause(window):
    answers = iter([_payload("F000002", PauseReason.CONFLICT), None])
    dialog = PauseDialog(window._root, _payload(), lambda _r: next(answers))
    try:
        dialog.choose(Resolution.RELOAD)
        assert dialog.winfo_exists() and "F000002" in dialog._file.cget("text")
        dialog.choose(Resolution.SKIP)
        assert not dialog.winfo_exists()
    finally:
        if dialog.winfo_exists():
            dialog.destroy()


def test_closing_the_pause_dialog_resolves_nothing(window):
    chosen: list[Resolution] = []
    dialog = PauseDialog(window._root, _payload(), lambda r: chosen.append(r))  # type: ignore[arg-type]
    dialog.leave_paused()
    assert chosen == [] and dialog.left_paused and not dialog.winfo_exists()


# --------------------------------------------------------------------------- #
# Review
# --------------------------------------------------------------------------- #


def test_review_promote_needs_override_for_unknown_then_writes_inventory(harness: Harness):
    window = harness.window
    _ready_to_classify(harness, **{"f1.txt": "nothing\n"})
    classify = window._classify_screen
    classify._present_pause = lambda: None
    classify._on_start()
    classify._on_step()
    classify._resolve(Resolution.SKIP)

    review = window._review_screen
    review.refresh()
    review._on_promote()
    assert "Select a proposal" in window._status.get()
    review._proposals.tree.selection_set(review._proposals.tree.get_children()[0])
    review._on_proposal_selected()
    assert "Match: UNKNOWN" in review._detail.get("1.0", "end")
    assert review._reviewer.get() == DEMO_USERNAME

    review._on_promote()
    assert "doc-type override" in window._status.get()
    review._doc_type.set("not_a_type")
    review._on_promote()
    assert "controlled vocabulary" in window._status.get()
    review._doc_type.set("motion_draft")
    review._issue_tags.set("custody, contempt")
    review._on_promote()
    assert "Promoted P000001" in window._status.get()
    (doc,) = review._inventory.rows()
    assert doc[2] == "motion_draft" and doc[8] == "custody, contempt"
    assert review._proposals.rows() == [], "promoted rows leave the pending list"
    assert any(r[3] == "promote" for r in review._log.rows())


def test_review_reject_needs_a_reason(harness: Harness):
    window = harness.window
    _ready_to_classify(harness, **{"f1.txt": "nothing\n"})
    classify = window._classify_screen
    classify._present_pause = lambda: None
    classify._on_start()
    classify._on_step()
    classify._resolve(Resolution.SKIP)

    review = window._review_screen
    review.refresh()
    review._proposals.tree.selection_set(review._proposals.tree.get_children()[0])
    review._on_reject()
    assert "reason" in window._status.get()
    review._notes.set("wrong file")
    review._on_reject()
    assert "Rejected P000001" in window._status.get()
    review._status_filter.set("Rejected")
    review._refresh_proposals()
    assert [r[6] for r in review._proposals.rows()] == ["REJECTED"]


# --------------------------------------------------------------------------- #
# Docket
# --------------------------------------------------------------------------- #


def test_open_debug_chrome_button_needs_login_but_no_case(window):
    screen = window._docket_screen
    screen._open_browser.invoke()
    assert "Log in first" in window._status.get()
    _login(window)
    assert window.case_id is None
    screen._open_browser.invoke()
    assert screen._docket.debug_browser_opened
    assert "Debug Chrome is ready" in window._status.get()


@pytest.mark.parametrize("text,expected", [
    ("", None),
    ("1980-01-02", date(1980, 1, 2)),
    ("01/02/1980", date(1980, 1, 2)),
])
def test_docket_date_input_formats(text, expected):
    assert _parse_search_date(text) == expected


def test_docket_birth_filters_without_filing_dates(harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    screen._label.set("Jane")
    screen._mode.set("Party name")
    screen._first_name.set("Jane")
    screen._last_name.set("Doe")
    screen._dob_from.set("01/02/1980")
    screen._dob_to.set("1980-01-02")
    screen._save_search.invoke()
    search = screen._searches.first_selected()
    assert search is not None
    assert search.params.mode is SearchMode.PARTY
    assert search.params.start_date is None and search.params.end_date is None
    assert search.params.dob_from == search.params.dob_to == date(1980, 1, 2)
    assert "birth 1980-01-02 to 1980-01-02" in screen._searches.rows()[0][3]


def test_docket_invalid_birth_date_names_the_field(window):
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    screen._label.set("Jane")
    screen._mode.set("Party name")
    screen._first_name.set("Jane")
    screen._last_name.set("Doe")
    screen._dob_from.set("02/30/1980")
    screen._save_search.invoke()
    assert "Birth date from" in window._status.get()
    assert "YYYY-MM-DD or MM/DD/YYYY" in window._status.get()
    assert screen._searches.rows() == []


@pytest.mark.parametrize("label,role", [
    ("Plaintiff", PartyRole.PLAINTIFF),
    ("Defendant", PartyRole.DEFENDANT),
    ("Attorney", PartyRole.ATTORNEY),
    ("(none)", PartyRole.NONE),
])
def test_docket_visible_controls_save_run_and_download_at_minimum_size(harness, label, role):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    harness.portal.publish("20CVD006144-590", style="Jane Doe v. John Doe")
    window.root.deiconify()
    window.root.geometry("960x640")
    window._tabs.select(screen)
    window.root.update()

    def assert_visible(widget):
        assert widget.winfo_ismapped()
        x = widget.winfo_rootx() - screen.winfo_rootx()
        y = widget.winfo_rooty() - screen.winfo_rooty()
        assert 0 <= x < x + widget.winfo_width() <= screen.winfo_width()
        assert 0 <= y < y + widget.winfo_height() <= screen.winfo_height()

    for button in (screen._open_browser, screen._save_search, screen._run_search, screen._download_dockets):
        assert_visible(button)
    assert_visible(screen._role)
    screen._label.set("Jane's cases")
    screen._mode.set("Case number")
    screen._case_number.set("20CVD006144-590")
    screen._tracked_party.set("Jane Doe")
    screen._role.set(label)
    screen._save_search.invoke()
    assert screen._searches.first_selected().tracked_party_role is role
    assert screen._pages.select() == str(screen._saved_page)
    assert screen._searches.rows()[0][5] == label
    screen.refresh()
    assert screen._searches.first_selected().tracked_party_role is role

    screen._run_search.invoke()
    assert "1 case(s) seen" in window._status.get()
    assert screen._pages.select() == str(screen._runs_page)
    screen._dest.insert(0, str(harness.tmp))
    screen._download_dockets.invoke()
    assert "1 saved" in window._status.get()
    assert list((harness.tmp / "Case No. 20CVD006144-590" / "Docket").glob("*.pdf"))


def test_docket_save_run_changes_and_delete(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    harness.portal.publish(
        "20CVD006144-590", style="HENSLEY V. CIONE", status="Pending", judge="Culler, Jena", filed_date=date(2020, 5, 1),
        events=(("1", date(2020, 5, 1), "Complaint", "Plaintiff", "", "05/01/2020"),),
    )

    screen._on_save()
    assert "Enter a label" in window._status.get()
    screen._label.set("opposing counsel")
    screen._on_save()
    assert "needs a bar number" in window._status.get(), "bar number missing"
    screen._bar_number.set("12345")
    screen._start_date.set("junk")
    screen._on_save()
    assert "YYYY-MM-DD" in window._status.get()
    screen._start_date.clear()
    screen._on_save()
    assert "Saved search 1" in window._status.get()
    assert [r[1:3] for r in screen._searches.rows()] == [("opposing counsel", "attorney")]
    assert screen._searches.first_selected().id == 1

    screen._on_run()
    assert "1 case(s) seen, 0 change(s)" in window._status.get()
    assert [r[2] for r in screen._runs.rows()] == ["complete"]
    assert [r[:2] for r in screen._cases.rows()] == [("20CVD006144-590", "HENSLEY V. CIONE")]

    harness.portal.update("20CVD006144-590", status="Disposed")
    screen._on_run()
    assert "1 change(s)" in window._status.get()
    assert [r[:4] for r in screen._changes.rows()] == [("20CVD006144-590", "status", "Pending", "Disposed")]

    screen._dest.insert(0, str(harness.tmp))
    screen._on_print()
    assert "1 saved" in window._status.get()
    assert list((harness.tmp / "Case No. 20CVD006144-590" / "Docket").glob("* Case No. 20CVD006144-590 Docket.pdf"))

    screen._confirm = lambda _q: False
    screen._on_delete()
    assert screen._searches.rows() != []
    screen._confirm = lambda _q: True
    screen._on_delete()
    assert "Deleted search 1" in window._status.get()
    assert screen._searches.rows() == []


def test_docket_incomplete_run_and_pdf_summary_remain_visible(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    harness.portal.publish("20CVD006144-590", style="X V. Y")
    harness.portal.incomplete = ("Grid", 2, "navigation_timeout")
    screen._label.set("s")
    screen._bar_number.set("12345")
    screen._on_save()
    screen._on_run()
    assert "Collection incomplete" in window._status.get()
    assert "1 case(s) stored" in window._status.get()
    assert screen._runs.first_selected().status.value == "failed"
    assert screen._pages.select() == str(screen._runs_page)
    assert len(screen._cases.rows()) == 1
    screen._dest.insert(0, str(harness.tmp))
    screen._on_print()
    assert "Collection incomplete" in window._status.get()
    assert "1 saved, 0 failed" in window._status.get()


def test_docket_captcha_is_a_human_gate(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    harness.portal.publish("20CVD006144-590", style="X V. Y")
    harness.portal.captcha = True
    asked = []
    screen._on_captcha = lambda: asked.append(True)
    screen._label.set("s")
    screen._case_number.set("20CVD006144-590")
    screen._mode.set("Case number")
    screen._on_save()
    screen._on_run()
    assert asked == [True] and "1 case(s) seen" in window._status.get()


# --------------------------------------------------------------------------- #
# Mail
# --------------------------------------------------------------------------- #


def test_mail_connect_search_import(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    sent = datetime(2024, 3, 1, 12, 0, tzinfo=timezone.utc)
    harness.mailbox.add("m1", subject="Re: 20-CVD-6144 hearing", from_addr="white@example.com",
                        to_addr=harness.mailbox.user_email, sent_at=sent, body="See attached.",
                        attachments={"notice.pdf": b"%PDF-1.4\n%%EOF\n"})
    harness.mailbox.add("m2", subject="Newsletter", from_addr="news@example.com",
                        to_addr=harness.mailbox.user_email, sent_at=sent)
    screen = window._mail_screen

    screen._on_search()
    assert "Enter a case number" in window._status.get()
    screen._case_number.set("20-CVD-6144")
    screen._on_search()
    assert "Connect to the mailbox first" in window._status.get()

    screen._credentials.insert(0, str(harness.tmp / "missing.json"))
    screen._on_connect()
    assert "credentials file" in window._status.get()
    screen._credentials.delete(0, "end")
    screen._credentials.insert(0, harness.mailbox.credentials_path)
    screen._on_connect()
    assert "Connected to demo@example.com" in window._status.get()

    screen._on_search()
    assert [r[0] for r in screen._messages.rows()] == ["m1"]
    assert "1 message(s) found, 1 not yet imported" in screen._found.cget("text")

    screen._on_import()
    assert "Select at least one message" in window._status.get()
    screen._messages.select_all()
    screen._on_import()
    assert "Choose the destination folder" in window._status.get()
    dest = harness.tmp / "normalized"
    dest.mkdir()
    screen._dest.insert(0, str(dest))
    screen._on_import()
    assert "1 imported, 0 skipped, 0 failed" in window._status.get()
    assert [r[0] for r in screen._imported.rows()] == ["m1"]
    assert [r[7] for r in screen._messages.rows()] == ["yes"]
    assert (dest / "m1" / "message.pdf").is_file() and (dest / "m1" / "notice.pdf").is_file()

    screen._on_import()
    assert "0 imported, 1 skipped" in window._status.get()

    screen._on_prune()
    assert "still has its files" in window._status.get()
    for f in (dest / "m1").iterdir():
        f.unlink()
    screen._on_prune()
    assert "Forgot 1 import(s)" in window._status.get()
    assert screen._imported.rows() == []

    screen._case_number.set("")
    screen.refresh()
    assert screen._case_number.get() == "20-CVD-6144"
    assert screen._after.get() == datetime.now(timezone.utc).date().isoformat()
    screen._on_disconnect()
    assert "Disconnected" in window._status.get()


def test_progress_time_left_from_bytes():
    from src.ui.screens.base import _time_left

    assert _time_left(10.0, 0, 0) == ""
    assert _time_left(10.0, 0, 100) == ""
    assert _time_left(10.0, 100, 100) == ""
    assert _time_left(30.0, 25, 100) == " (~1m 30s remaining)"


# --------------------------------------------------------------------------- #
# Schedule, forms, setup
# --------------------------------------------------------------------------- #


def test_schedule_configure_run_now_and_run_due(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._schedule_screen
    docket = window._docket_screen
    harness.portal.publish("20CVD006144-590", style="HENSLEY V. CIONE", status="Pending")
    docket._label.set("my case")
    docket._case_number.set("20CVD006144-590")
    docket._mode.set("Case number")
    docket._on_save()

    screen._on_run_due()
    assert "Nothing is due" in window._status.get()
    screen._min.set("x")
    screen._on_configure()
    assert "whole numbers" in window._status.get()
    screen._enabled.set(True)
    screen._min.set("2")
    screen._max.set("5")
    screen._on_configure()
    assert "at least 5" in window._status.get()
    screen._min.set("5")
    screen._on_configure()
    assert "Next run" in window._status.get() and "next run" in screen._state.cget("text")

    screen._on_run_now()
    assert "Batch 1 complete: 1 search(es) run, 0 failed, 0 change(s)" in window._status.get()
    assert [r[3] for r in screen._history.rows()] == ["complete"]
    screen._on_run_due()
    assert "Nothing is due" in window._status.get()
    harness.clock.advance(5)
    harness.portal.update("20CVD006144-590", status="Disposed")
    screen._on_run_due()
    assert "Batch 2 complete: 1 search(es) run, 0 failed, 1 change(s)" in window._status.get()
    assert [r[0] for r in screen._history.rows()] == ["2", "1"]

    harness.portal.failing.add("20CVD006144-590")
    screen._on_run_now()
    assert "Batch 3 partial: 1 search(es) run, 1 failed" in window._status.get()


def test_forms_download_skips_and_validates_county(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._forms_screen
    harness.site.publish(FormsListing.AOC_FORMS, "Civil Summons", pdf=b"%PDF-1.4\n%%EOF\n")
    harness.site.publish(FormsListing.LOCAL_RULES, "Wake Rules", county="Wake")

    screen._on_download()
    assert "destination folder" in window._status.get()
    screen._dest.insert(0, str(harness.tmp))
    screen._on_download()
    assert "1 saved, 0 skipped, 0 failed" in window._status.get()
    assert (harness.tmp / "Civil Summons.pdf").read_bytes() == b"%PDF-1.4\n%%EOF\n"
    screen._on_download()
    assert "0 saved, 1 skipped" in window._status.get()

    screen._listing.set("Local rules and forms (by county)")
    screen._county.set("Narnia")
    screen._on_download()
    assert "Narnia" in window._status.get()
    screen._county.set("Wake")
    screen._on_download()
    assert "1 saved" in window._status.get()
    assert [r[1:3] for r in screen._reports.rows()] == [("local_rules", "Wake"), ("aoc_forms", ""), ("aoc_forms", "")]

    harness.site.online = False
    screen._on_download()
    assert "NC Courts site" in window._status.get()


def test_setup_checks_probe_and_diagnostics_tail(harness: Harness):
    window = harness.window
    _login(window)
    screen = window._setup_screen
    assert len(screen._results.rows()) == 6, "checks run when the tab refreshes"
    screen._on_run_checks()
    rows = screen._results.rows()
    assert [r[0] for r in rows] == ["Chrome", "Debug browser", "Tesseract OCR", "Ghostscript", "Documents folder", "Saved data"]
    assert "Not ready: Chrome" in window._status.get()
    assert rows[4][2] == "Not configured" and rows[5][2] == "OK"

    harness.env.install(CheckId.CHROME, r"C:\chrome.exe")
    screen._documents.insert(0, str(harness.tmp / "Docs"))
    screen._on_run_checks()
    assert window._status.get() == "Ready."
    assert (harness.tmp / "Docs").is_dir() and list((harness.tmp / "Docs").iterdir()) == []

    blocker = harness.tmp / "file.txt"
    blocker.write_text("x")
    screen._documents.delete(0, "end")
    screen._documents.insert(0, str(blocker))
    screen._on_run_checks()
    assert "Not ready: Documents folder" in window._status.get()
    assert screen._results.rows()[4][2] == "Error" and screen._results.rows()[4][4]

    harness.env.append_log("line one")
    harness.env.append_log("line two")
    screen._on_diagnostics()
    assert screen.log_text() == "line one\nline two"
    screen._max_lines.set("1")
    screen._on_diagnostics()
    assert screen.log_text() == "line two" and "Loaded 1 log line(s)" in window._status.get()
    harness.env.break_log("Permission denied")
    screen._on_diagnostics()
    assert "Permission denied" in screen._facts.cget("text") and screen.log_text() == ""


def test_docket_edit_saved_search(harness: Harness):
    window = harness.window
    _login(window)
    _new_case(window)
    screen = window._docket_screen
    screen._edit_search.invoke()
    assert "Select a saved search first" in window._status.get()
    screen._label.set("opposing counsel")
    screen._bar_number.set("12345")
    screen._start_date.set("01/02/2024")
    screen._tracked_party.set("White")
    screen._role.set("Opposing counsel")
    screen._save_search.invoke()
    original = screen._searches.first_selected()

    screen._edit_search.invoke()
    assert screen._pages.select() == str(screen._new_search_page)
    assert screen._pages.tab(screen._new_search_page, "text") == "Edit search"
    assert (screen._label.get(), screen._mode.get(), screen._bar_number.get(), screen._start_date.get(),
            screen._tracked_party.get(), screen._role.get()) == (
        "opposing counsel", "Attorney bar number", "12345", "2024-01-02", "White", "Opposing counsel")

    screen._mode.set("Case number")
    screen._case_number.set("")
    screen._save_search.invoke()
    assert screen._searches.first_selected() == original  # invalid edit changes nothing
    screen._case_number.set("20CVD006144-590")
    screen._label.set("one case")
    screen._save_search.invoke()
    assert "Updated search 1: one case" in window._status.get()
    (updated,) = [s for s in screen._docket.searches(window.session, window.case_id)]
    assert (updated.id, updated.label, updated.params.mode, updated.params.case_number, updated.created_at) == (
        original.id, "one case", SearchMode.CASE_NUMBER, "20CVD006144-590", original.created_at)
    assert screen._pages.tab(screen._new_search_page, "text") == "New search"
    assert screen._label.get() == "" and screen._save_search.cget("text") == "Save search"

    screen._edit_search.invoke()
    screen._cancel_edit.invoke()
    screen._label.set("second")
    screen._bar_number.set("999")
    screen._mode.set("Attorney bar number")
    screen._save_search.invoke()
    assert len(screen._searches.rows()) == 2


def test_docket_tab_says_more_states_are_planned(window):
    def texts(widget):
        for child in widget.winfo_children():
            yield str(child.cget("text")) if "text" in child.keys() else ""
            yield from texts(child)

    assert "More states planned." in set(texts(window.root))


def test_catalog_setup_activates_the_selected_rule(harness: Harness, monkeypatch):
    window = harness.window
    _login(window)
    _new_case(window)
    calls = []
    rules = SimpleNamespace(
        rules=lambda session, case_id: [],
        activate=lambda session, case_id, rule_id, actor: calls.append(rule_id)
        or SimpleNamespace(rule_id=rule_id, version=2),
    )
    vocabulary = SimpleNamespace(entries=lambda session, case_id: [])
    screen = CatalogSetupScreen(window.root, window, vocabulary, rules)
    monkeypatch.setattr(screen._list, "first_selected", lambda: SimpleNamespace(rule_id="R1"))
    screen._on_activate()
    assert calls == ["R1"]
    assert window._status.get() == "Activated R1 v2."
