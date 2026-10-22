"""UI-only click-to-rule flow with a contract fake and native Tk PNG rendering."""

from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace
import struct
import tkinter as tk
from unittest.mock import Mock
import zlib

import pytest
import fitz

from contracts import (
    Medium, OcrQualityStatus, PausePayload, PauseReason, Resolution, Session, User,
    MatchStatus, RunStatus, SourceContext,
)
from contracts.registry import DocType, FieldSpec
from contracts.rule_authoring import (
    ClickRuleDraft, ClickTarget, ExtractorSelfTest, PdfRulePage, RuleAuthoring, RuleAuthoringError,
)
from contracts.rules import DryRunMatch, DryRunReport, Rule, RuleDefinition, RuleTerm
from contracts.vocab import EventDateBasis, PrivilegeClass, RuleStatus
from src.ui.errors import describe_error
from src.ui.main_window import MainWindow
from src.ui.pause_dialog import PauseDialog
from src.ui.rule_authoring_dialog import RuleAuthoringDialog
from src.ui.screens.classify import ClassifyScreen
from tests.catalog_helpers import FILLED


NOW = datetime(2026, 10, 21, tzinfo=timezone.utc)


def _png(width, height):
    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(
            ">I", zlib.crc32(kind + content),
        )
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff\xff\xff" * width) * height))
        + chunk(b"IEND", b"")
    )


class FakeAuthoring(RuleAuthoring):
    def __init__(self):
        self.calls = []
        self.fail = None
        self.doc_type = DocType(
            "statement", "finance", (FieldSpec("amount", "money", True),),
            ("title", "issuer"), None, EventDateBasis.FILED, PrivilegeClass.NONE, (), False,
        )
        self.draft = ClickRuleDraft("draft-1", "file-1", self.doc_type, RuleDefinition("R1", "statement", ()))
        self.rule = None
        self.png = _png(1800, 1600)

    def _record(self, name, *args):
        self.calls.append((name, args))
        if self.fail == name:
            raise RuleAuthoringError("selection or draft is invalid")

    def doc_types(self, session):
        self._record("doc_types", session)
        return [self.doc_type]

    def begin(self, session, case_id, run_id, rule_id, doc_type):
        self._record("begin", session, case_id, run_id, rule_id, doc_type)
        self.draft = replace(self.draft, definition=replace(self.draft.definition, rule_id=rule_id, doc_type=doc_type))
        return self.draft

    def page(self, session, draft_id, page):
        self._record("page", session, draft_id, page)
        return PdfRulePage(page, 2, 1800, 1600, self.png)

    def select(self, session, draft_id, page, box, target, name=""):
        self._record("select", session, draft_id, page, box, target, name)
        definition = self.draft.definition
        if target is ClickTarget.REQUIRED:
            definition = replace(definition, required=definition.required + (RuleTerm("Statement", name),))
        elif target is ClickTarget.FORBIDDEN:
            definition = replace(definition, forbidden=definition.forbidden + (RuleTerm("Cancelled"),))
        else:
            definition = replace(definition, extractors=((name, r"Amount:\s*(\d+)"),))
        tests = (ExtractorSelfTest("amount", "42", "42", True),) if definition.extractors else ()
        self.draft = replace(self.draft, definition=definition, self_tests=tests, confirmed_version=None)
        return self.draft

    def edit(self, session, draft_id, definition):
        self._record("edit", session, draft_id, definition)
        self.draft = replace(self.draft, definition=definition, confirmed_version=None)
        return self.draft

    def confirm(self, session, draft_id, actor):
        self._record("confirm", session, draft_id, actor)
        self.rule = Rule(self.draft.definition, 1, RuleStatus.DRAFT, NOW, actor)
        return self.rule

    def dry_run(self, session, draft_id):
        self._record("dry_run", session, draft_id)
        return DryRunReport(
            self.draft.definition.rule_id, 1, 3,
            (DryRunMatch("file-1", (), ("R-old",), (("amount", True),), True),), 1, 1.0,
        )

    def activate(self, session, draft_id, actor):
        self._record("activate", session, draft_id, actor)
        self.rule = replace(self.rule, status=RuleStatus.ACTIVE)
        return self.rule


@pytest.fixture
def root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def session():
    return Session("opaque-test-session", User(1, "human", NOW), NOW)


@pytest.fixture
def editor(root, session):
    service = FakeAuthoring()
    dialog = RuleAuthoringDialog(root, session, 7, "run-1", service)
    dialog._rule_id.insert(0, "R1")
    dialog._begin()
    root.update()
    yield dialog, service
    if dialog.winfo_exists():
        dialog.destroy()


def _event(x=20, y=30):
    return SimpleNamespace(x=x, y=y)


def _click(dialog, x=20, y=30):
    dialog._press(_event(x, y))
    dialog._select(_event(x, y))


def _payload(reason=PauseReason.NO_RULE_MATCHED):
    return PausePayload(
        "file-1", "statement.pdf", Medium.PDF_TEXT, 100, 2, OcrQualityStatus.OK,
        ("Statement Amount: 42",), (), (), reason, (), (), 1, 3, 0,
    )


@pytest.mark.parametrize("code,action", [
    ("dry_run_required", "Dry-run"),
    ("confirmation_required", "Confirm draft"),
    ("text_selection", "Click a printed word"),
    ("field_context", "field label"),
    ("extractor_self_test", "save edits"),
    ("page", "existing page"),
    ("box", "within the displayed PDF"),
    ("box_bounds", "entire selection"),
    ("draft_owner", "Sign in again"),
    ("stale_pause", "reopen"),
    ("unknown_code", "Review the draft"),
])
def test_authoring_error_is_translated_in_error_table(code, action):
    message = describe_error(RuleAuthoringError(code))
    assert action in message
    if "_" in code:
        assert code not in message
    assert "not changed" not in message


def test_tk_image_error_is_translated_in_error_table():
    assert "Could not display the PDF page image" in describe_error(tk.TclError("invalid PNG"))


def test_begin_passes_pause_context_and_native_png_page(editor, session):
    dialog, service = editor
    assert [name for name, _ in service.calls] == ["doc_types", "begin"]
    assert service.calls[-1][1] == (session, 7, "run-1", "R1", "statement")
    dialog._load_page()
    assert service.calls[-1] == ("page", (session, "draft-1", 1))
    assert dialog._image.width() == 1800
    assert dialog._image.height() == 1600
    assert dialog._canvas.coords(dialog._canvas.find_all()[0]) == [0, 0]
    assert tuple(dialog._name["values"]) == ("title", "issuer")
    dialog._page_number.set("2")
    dialog._load_page()
    assert service.calls[-1] == ("page", (session, "draft-1", 2))
    dialog._page_number.set("bad")
    before = len(service.calls)
    dialog._load_page()
    assert len(service.calls) == before
    assert "whole page number" in dialog._status.get()


def test_scroll_click_and_reverse_drag_preserve_image_coordinates(editor, root):
    dialog, service = editor
    dialog._load_page()
    root.update()
    dialog._canvas.xview_moveto(.4)
    dialog._canvas.yview_moveto(.3)
    root.update()
    x, y = dialog._canvas.canvasx(20), dialog._canvas.canvasy(30)
    assert x > 20 and y > 30
    _click(dialog)
    assert service.calls[-1][0] == "select"
    assert service.calls[-1][1][3:] == ((x, y, x, y), ClickTarget.REQUIRED, "title")
    x0, y0 = dialog._canvas.canvasx(100), dialog._canvas.canvasy(110)
    x1, y1 = dialog._canvas.canvasx(10), dialog._canvas.canvasy(15)
    dialog._press(_event(100, 110))
    dialog._drag(_event(10, 15))
    dialog._select(_event(10, 15))
    assert service.calls[-1][1][3] == (x1, y1, x0, y0)


def test_target_selectors_and_self_test_results(editor):
    dialog, service = editor
    dialog._load_page()
    dialog._target.set(ClickTarget.FORBIDDEN.value)
    dialog._target_changed()
    assert dialog._name.instate(["disabled"])
    _click(dialog)
    assert service.calls[-1][1][-2:] == (ClickTarget.FORBIDDEN, "")
    dialog._target.set(ClickTarget.FIELD.value)
    dialog._target_changed()
    assert tuple(dialog._name["values"]) == ("amount",)
    _click(dialog)
    assert service.calls[-1][1][-2:] == (ClickTarget.FIELD, "amount")
    assert dialog._self_tests.rows() == [("amount", "42", "42", "PASS")]
    assert dialog._extractors.values() == (("amount", r"Amount:\s*(\d+)"),)
    dialog._render(replace(service.draft, self_tests=(ExtractorSelfTest("amount", "42", None, False),)))
    assert dialog._self_tests.rows() == [("amount", "42", "(no match)", "FAIL")]


def test_save_editable_fields_terms_regex_and_explicit_lifecycle(editor):
    dialog, service = editor
    dialog._required.add(("Statement", "title", "literal_word_boundary"))
    dialog._forbidden.add(("Cancelled", "literal_substring"))
    dialog._fields.add(("amount", "42"))
    dialog._extractors.add(("amount", r"Amount:\s*(\d+)"))
    assert dialog._dirty
    assert dialog._actions["confirm"].instate(["disabled"])
    before = len(service.calls)
    dialog._confirm()
    dialog._dry_run()
    dialog._activate()
    assert len(service.calls) == before
    dialog._save()
    definition = service.calls[-1][1][-1]
    assert definition.required[0].text == "Statement"
    assert definition.required[0].anchor_class == "title"
    assert definition.forbidden[0].text == "Cancelled"
    assert definition.fields == (("amount", "42"),)
    assert definition.extractors == (("amount", r"Amount:\s*(\d+)"),)
    dialog._confirm()
    assert service.rule.status is RuleStatus.DRAFT
    assert dialog._actions["activate"].instate(["disabled"])
    dialog._dry_run()
    assert dialog._report.rows() == [("file-1", "R-old", "amount: PASS", "YES")]
    assert "3 files checked" in dialog._report_summary["text"]
    assert "1 new conflicts" in dialog._report_summary["text"]
    assert dialog._actions["activate"].instate(["!disabled"])
    dialog._activate()
    assert service.rule.status is RuleStatus.ACTIVE
    assert "still paused" in dialog._status.get()
    assert [name for name, _ in service.calls] == [
        "doc_types", "begin", "edit", "confirm", "dry_run", "activate",
    ]


def test_unsaved_edits_block_all_actions_and_pdf_selection(editor):
    dialog, service = editor
    dialog._load_page()
    _click(dialog)
    dialog._confirm()
    dialog._dry_run()
    dialog._required.rows[0][0][0].set("Changed term")
    assert dialog._dirty
    before = len(service.calls)
    dialog._confirm()
    dialog._dry_run()
    dialog._activate()
    _click(dialog)
    assert len(service.calls) == before
    for key in ("confirm", "dry_run", "activate"):
        assert dialog._actions[key].instate(["disabled"])
    service.fail = "edit"
    dialog._save()
    assert dialog._dirty
    assert "Could not complete the rule draft action" in dialog._status.get()
    service.fail = None
    dialog._save()
    assert not dialog._dirty
    assert dialog._actions["dry_run"].instate(["disabled"])
    dialog._activate()
    assert service.calls[-1][0] == "edit"


def test_failed_service_calls_do_not_grant_activation(editor):
    dialog, service = editor
    service.fail = "confirm"
    dialog._confirm()
    assert not dialog._confirmed
    service.fail = None
    dialog._confirm()
    dialog._dry_run()
    assert dialog._tested
    service.fail = "dry_run"
    dialog._dry_run()
    assert not dialog._tested
    assert dialog._actions["activate"].instate(["disabled"])
    service.fail = "confirm"
    dialog._confirm()
    assert not dialog._confirmed
    before = len(service.calls)
    dialog._activate()
    assert len(service.calls) == before


@pytest.mark.parametrize("operation", ["page", "select", "activate"])
def test_operation_errors_are_rendered_without_changing_draft(editor, operation):
    dialog, service = editor
    dialog._load_page()
    if operation == "activate":
        dialog._confirm()
        dialog._dry_run()
    saved = dialog._draft
    service.fail = operation
    before = len(service.calls)
    if operation == "page":
        dialog._load_page()
    elif operation == "select":
        _click(dialog)
    else:
        dialog._activate()
    assert len(service.calls) == before + 1
    assert dialog._draft is saved
    assert "Could not complete the rule draft action" in dialog._status.get()
    if operation == "activate":
        assert service.rule.status is RuleStatus.DRAFT


def test_invalid_png_renders_actionable_image_error_and_preserves_visible_page(editor):
    dialog, service = editor
    dialog._load_page()
    image = dialog._image
    service.png = b"not a PNG"
    dialog._load_page()
    assert dialog._image is image
    assert "Could not display the PDF page image" in dialog._status.get()
    assert "Show page again" in dialog._status.get()


def test_doc_type_and_begin_errors_do_not_create_a_draft(root, session):
    service = FakeAuthoring()
    service.fail = "doc_types"
    dialog = RuleAuthoringDialog(root, session, 7, "run-1", service)
    try:
        assert dialog._draft is None
        assert dialog._begin_button.instate(["disabled"])
        assert "Could not complete the rule draft action" in dialog._status.get()
    finally:
        dialog.destroy()
    service.fail = None
    dialog = RuleAuthoringDialog(root, session, 7, "run-1", service)
    try:
        service.fail = "begin"
        dialog._begin()
        assert dialog._draft is None
        assert dialog._begin_button.instate(["!disabled"])
        assert dialog._page_button.instate(["disabled"])
    finally:
        dialog.destroy()


@pytest.mark.parametrize("reason", list(PauseReason))
def test_pause_authoring_only_available_for_unknown_or_incomplete(root, reason):
    callback = Mock()
    resolver = Mock(return_value=None)
    pause = PauseDialog(root, _payload(reason), resolver, author=callback)
    try:
        eligible = reason in (PauseReason.NO_RULE_MATCHED, PauseReason.INCOMPLETE)
        assert pause._author_button.instate(["!disabled"]) == eligible
        assert [b["text"] for b in pause._buttons] == ["Skip", "Reload", "Abort"]
        pause.author_rule()
        assert callback.call_count == int(eligible)
        resolver.assert_not_called()
    finally:
        pause.destroy()


def test_end_to_end_pause_editor_activation_then_human_reload(root, session):
    service = FakeAuthoring()
    chosen = []
    editors = []

    def author(parent):
        assert all(button.instate(["disabled"]) for button in parent._buttons)
        parent.choose(Resolution.RELOAD)
        assert not chosen
        dialog = RuleAuthoringDialog(parent, session, 7, "run-1", service)
        editors.append(dialog)
        failures = []

        def human_steps():
            try:
                dialog._rule_id.insert(0, "R1")
                dialog._begin_button.invoke()
                dialog._page_button.invoke()
                dialog._canvas.event_generate("<ButtonPress-1>", x=20, y=30)
                dialog._canvas.event_generate("<ButtonRelease-1>", x=20, y=30)
                dialog._actions["confirm"].invoke()
                dialog._actions["dry_run"].invoke()
                assert not chosen
                assert service.rule.status is RuleStatus.DRAFT
                dialog._actions["activate"].invoke()
                assert service.rule.status is RuleStatus.ACTIVE
                assert not chosen
            except BaseException as exc:
                failures.append(exc)
            finally:
                dialog.destroy()

        dialog.after(30, human_steps)
        dialog.show()
        if failures:
            raise failures[0]

    pause = PauseDialog(root, _payload(), lambda r: chosen.append(r), author=author)
    root.update()
    pause.author_rule()
    assert len(editors) == 1
    assert pause.winfo_exists()
    assert not chosen
    assert all(button.instate(["!disabled"]) for button in pause._buttons)
    pause.choose(Resolution.RELOAD)
    assert chosen == [Resolution.RELOAD]


def test_classify_and_main_window_accept_optional_service(root, session, monkeypatch):
    service = FakeAuthoring()
    shell = SimpleNamespace(root=root, session=session, case_id=7, set_status=Mock(), fail=Mock())
    screen = ClassifyScreen(root, shell, Mock(), rule_authoring=service)
    screen._run_id = "run-1"
    screen._remember("run-1", _payload())
    dialog = Mock()
    constructor = Mock(return_value=dialog)
    monkeypatch.setattr("src.ui.screens.classify.RuleAuthoringDialog", constructor)
    screen._author_rule(root)
    constructor.assert_called_once_with(root, session, 7, "run-1", service)
    dialog.show.assert_called_once()
    pause_type = Mock()
    monkeypatch.setattr("src.ui.screens.classify.PauseDialog", pause_type)
    screen._present_pause()
    assert pause_type.call_args.kwargs["author"] == screen._author_rule
    notifier = Mock()
    window = MainWindow(Mock(), Mock(), Mock(), classifier=Mock(), rule_authoring=service, notifier=notifier)
    try:
        assert window._classify_screen._rule_authoring is service
        assert window._notify_screen._notifier is notifier
    finally:
        window.destroy()


def test_real_catalog_window_click_draft_activate_and_explicit_reload(
    root, catalog, tmp_path, monkeypatch,
):
    """Exercise actual services and modal screens, not just fake callbacks."""
    catalog.auth.register("operator", "correct horse")
    session = catalog.auth.login("operator", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    originals = tmp_path / "ui-originals"
    originals.mkdir()
    for name, date in (("first.pdf", "10/09/2026"), ("second.pdf", "10/10/2026")):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((72, 72), "DRAFT")
            page.insert_text((72, 105), f"Drafted on: {date}")
            page.insert_textbox(
                fitz.Rect(72, 180, 520, 700),
                "Synthetic document body for the existing OCR quality gate. " * 14,
            )
            pdf.save(originals / name)
    hashes = {path: sha256(path.read_bytes()).digest() for path in originals.iterdir()}
    catalog.intake.intake(session, case.id, str(originals), SourceContext.LOCAL_DISK)
    window = MainWindow(
        catalog.auth, catalog.cases, catalog.intake, classifier=catalog.classifier,
        rule_authoring=catalog.authoring, session=session,
    )
    screen = window._classify_screen
    failures = []
    visited = []
    original_pause_show = PauseDialog.show
    original_editor_show = RuleAuthoringDialog.show

    def show_editor(dialog):
        def operate_editor():
            try:
                visited.append("editor")
                dialog._type.set(catalog.doc_type.name)
                dialog._rule_id.insert(0, "UI_CLICK")
                dialog._begin_button.invoke()
                assert dialog._draft is not None, dialog._status.get()
                dialog._page_button.invoke()
                assert dialog._image is not None, dialog._status.get()
                dialog.update_idletasks()
                pause = catalog.classifier.pause(session, screen._run_id)
                record = catalog.intake.get_file(session, case.id, pause.file_id)
                with fitz.open(record.original_path) as pdf:
                    title_box = pdf[0].search_for("DRAFT")[0]
                    date = "10/09/2026" if "10/09/2026" in pause.text_pages[0] else "10/10/2026"
                    date_box = pdf[0].search_for(date)[0]
                _click(dialog, (title_box.x0 + title_box.x1) / 2, (title_box.y0 + title_box.y1) / 2)
                assert dialog._required.values()[0][0] == "DRAFT"
                dialog._target.set(ClickTarget.FIELD.value)
                dialog._target_changed()
                dialog._name.set("date_drafted")
                dialog._press(_event(date_box.x0, date_box.y0))
                dialog._drag(_event(date_box.x1, date_box.y1))
                dialog._select(_event(date_box.x1, date_box.y1))
                assert dialog._self_tests.rows() == [("date_drafted", date, date, "PASS")]
                regex = dialog._extractors.rows[0][0][1]
                regex.set(regex.get())
                assert dialog._actions["confirm"].instate(["disabled"])
                dialog._actions["edit"].invoke()
                assert not dialog._dirty, dialog._status.get()
                assert dialog._self_tests.rows()[0][-1] == "PASS"
                dialog._actions["confirm"].invoke()
                assert catalog.rules.get_rule(session, case.id, "UI_CLICK").status is RuleStatus.DRAFT
                assert catalog.rules.rules(session, case.id, RuleStatus.ACTIVE) == []
                dialog._actions["dry_run"].invoke()
                assert len(dialog._report.rows()) == 2, dialog._status.get()
                assert all("PASS" in row[2] for row in dialog._report.rows())
                assert catalog.classifier.pause(session, screen._run_id) == pause
                dialog._actions["activate"].invoke()
                assert catalog.rules.get_rule(session, case.id, "UI_CLICK").status is RuleStatus.ACTIVE
                assert catalog.classifier.pause(session, screen._run_id) == pause
                assert catalog.review.inventory(session, case.id) == []
                visited.append("activated-still-paused")
            except BaseException as exc:
                failures.append(exc)
            finally:
                dialog.destroy()
        dialog.after(20, operate_editor)
        original_editor_show(dialog)

    def show_pause(pause):
        def operate_pause():
            try:
                visited.append("pause")
                pause._author_button.invoke()
                if failures:
                    raise failures[0]
                assert catalog.classifier.pause(session, screen._run_id) is not None
                visited.append("reload")
                pause._buttons[1].invoke()
            except BaseException as exc:
                failures.append(exc)
                if pause.winfo_exists():
                    pause.destroy()
        pause.after(20, operate_pause)
        original_pause_show(pause)

    monkeypatch.setattr(RuleAuthoringDialog, "show", show_editor)
    monkeypatch.setattr(PauseDialog, "show", show_pause)
    try:
        screen._on_start()
        screen._on_step()
        if failures:
            raise failures[0]
        assert visited == ["pause", "editor", "activated-still-paused", "reload"]
        run = next(r for r in catalog.classifier.runs(session, case.id) if r.run_id == screen._run_id)
        assert run.status is RunStatus.COMPLETE
        assert dict(run.counts)[MatchStatus.MATCHED] == 2
        assert catalog.review.inventory(session, case.id) == []
        assert all(sha256(path.read_bytes()).digest() == digest for path, digest in hashes.items())
    finally:
        window.destroy()
