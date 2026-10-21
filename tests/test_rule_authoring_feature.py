"""Feature regressions for PDF clicks and exact-version lifecycle gates."""

from dataclasses import replace
import re
import sqlite3

import fitz
import pytest

from contracts import (
    ClickTarget,
    LogAction,
    MatchMode,
    Resolution,
    RuleAuthoringError,
    RuleStateError,
    RuleStatus,
    RunStatus,
    SourceContext,
    StorageError,
    UnknownRuleError,
)
from src.features.rules import ProductionRuleLibrary
from tests.catalog_helpers import FILLED


@pytest.fixture
def editor(catalog, tmp_path):
    catalog.auth.register("clicker", "correct horse")
    session = catalog.auth.login("clicker", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(
        session, case.id,
        replace(FILLED, ocr_empty_text_threshold=1, ocr_low_text_threshold=1, ocr_low_text_per_page_threshold=1),
    )
    root = tmp_path / "pdfs"
    root.mkdir()
    for index, author in enumerate(("Alice Smith", "Bobby Jones")):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), "DRAFT")
            page.insert_text((72, 105), f"Author: {author}")
            page.insert_text((72, 140), "Drafted on: 10/09/2026")
            page.insert_text((72, 175), "Literal {case_no} token")
            page.insert_text((72, 210), "End of record")
            document.save(root / f"{index}.pdf")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    run = catalog.classifier.start(session, case.id)
    pause = catalog.classifier.step(session, run.run_id).pause
    assert pause is not None
    draft = catalog.authoring.begin(session, case.id, run.run_id, "CLICK_FEATURE", catalog.doc_type.name)
    record = catalog.intake.get_file(session, case.id, pause.file_id)

    def box(text):
        with fitz.open(record.original_path) as document:
            return tuple(document[0].search_for(text)[0])

    return catalog, session, case, run, pause, draft, record, box


def _required(editor):
    catalog, session, _, _, _, draft, _, box = editor
    return catalog.authoring.select(
        session, draft.draft_id, 1, box("DRAFT"), ClickTarget.REQUIRED, "draft_marker",
    )


def test_contextual_multitoken_field_and_direct_activation_gate(editor):
    catalog, session, case, run, pause, _, _, box = editor
    draft = _required(editor)
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, box("Alice Smith"), ClickTarget.FIELD, "author",
    )
    assert draft.self_tests[0].passed
    assert "Alice" not in dict(draft.definition.extractors)["author"]
    saved = catalog.authoring.confirm(session, draft.draft_id, "clicker")
    with pytest.raises(RuleStateError):
        catalog.rules.activate(session, case.id, saved.rule_id, "clicker")
    report = catalog.authoring.dry_run(session, draft.draft_id)
    assert len(report.matches) == 2
    assert report.extractor_success_rate == 1
    with pytest.raises(RuleStateError):
        catalog.rules.activate(session, case.id, saved.rule_id, "clicker")
    active = catalog.authoring.activate(session, draft.draft_id, "clicker")
    assert active.status is RuleStatus.ACTIVE
    assert catalog.classifier.pause(session, run.run_id) == pause
    logs = catalog.review.decision_log(session, case.id, pause.file_id)
    click = [entry for entry in logs if entry.action is LogAction.RULE_AUTHORED_CLICK]
    assert len(click) == 1 and click[0].rule_version == saved.version
    assert catalog.classifier.resolve(session, run.run_id, Resolution.RELOAD).run.status is RunStatus.COMPLETE


def test_click_version_gate_survives_production_library_restart(editor):
    catalog, session, case, _, _, _, _, _ = editor
    if not isinstance(catalog.rules, ProductionRuleLibrary):
        return
    draft = _required(editor)
    saved = catalog.authoring.confirm(session, draft.draft_id, "clicker")
    catalog.authoring.dry_run(session, draft.draft_id)
    database = catalog.rules._db.execute("PRAGMA database_list").fetchone()[2]
    reopened = ProductionRuleLibrary(
        database, catalog.auth, catalog.cases, catalog.intake, catalog.registry, catalog.vocabulary,
    )
    with pytest.raises(RuleStateError):
        reopened.activate(session, case.id, saved.rule_id, "clicker")


def test_clicked_template_text_is_not_substituted(editor):
    catalog, session, case, run, _, _, _, box = editor
    draft = catalog.authoring.select(
        session, editor[5].draft_id, 1, box("{case_no}"), ClickTarget.REQUIRED, "draft_marker",
    )
    assert "{case_no}" not in draft.definition.required[0].text
    term = draft.definition.required[0]
    assert term.match_mode is MatchMode.REGEX
    assert re.search(term.text, "{case_no}")
    assert not re.search(term.text, "x{case_no}")
    assert not re.search(term.text, "{case_no}x")
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    assert len(catalog.authoring.dry_run(session, draft.draft_id).matches) == 2
    catalog.authoring.activate(session, draft.draft_id, "clicker")
    assert catalog.classifier.resolve(session, run.run_id, Resolution.RELOAD).run.status is RunStatus.COMPLETE
    assert catalog.review.inventory(session, case.id) == []


def test_failed_dry_run_invalidates_prior_success(editor, monkeypatch):
    catalog, session, _, _, _, _, _, _ = editor
    draft = _required(editor)
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    catalog.authoring.dry_run(session, draft.draft_id)
    original = catalog.rules.dry_run

    def fail(*args, **kwargs):
        raise StorageError("dry_run_failed")

    monkeypatch.setattr(catalog.rules, "dry_run", fail)
    with pytest.raises(StorageError):
        catalog.authoring.dry_run(session, draft.draft_id)
    monkeypatch.setattr(catalog.rules, "dry_run", original)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "clicker")


def test_completed_dry_run_does_not_require_positive_matches(editor, monkeypatch):
    catalog, session, _, _, _, _, _, _ = editor
    draft = _required(editor)
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    report = catalog.rules.dry_run(session, editor[2].id, draft.definition.rule_id)
    report = replace(report, matches=(), new_conflicts=1, extractor_success_rate=0)
    monkeypatch.setattr(catalog.rules, "dry_run", lambda *args, **kwargs: report)
    assert catalog.authoring.dry_run(session, draft.draft_id) == report
    assert catalog.authoring.activate(session, draft.draft_id, "clicker").status is RuleStatus.ACTIVE


def test_extractor_ambiguity_across_the_whole_window_is_rejected(editor):
    catalog, session, _, _, _, draft, record, box = editor
    with fitz.open(record.original_path) as document:
        clone = fitz.open()
        clone.insert_pdf(document)
        clone.insert_pdf(document)
    clone.save(record.original_path)
    clone.close()
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.select(
            session, draft.draft_id, 1, box("Alice Smith"), ClickTarget.FIELD, "author",
        )
    untouched = catalog.authoring.edit(session, draft.draft_id, draft.definition)
    assert untouched.definition.extractors == () and untouched.self_tests == ()


def test_field_selection_outside_runtime_window_is_rejected(editor):
    catalog, session, case, _, _, draft, record, box = editor
    with fitz.open(record.original_path) as document:
        clone = fitz.open()
        clone.insert_pdf(document)
        clone.insert_pdf(document)
    clone.save(record.original_path)
    clone.close()
    settings = catalog.cases.settings(session, case.id)
    catalog.cases.update_settings(session, case.id, replace(settings, first_pages_ocr_window=1))
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.select(
            session, draft.draft_id, 2, box("Alice Smith"), ClickTarget.FIELD, "author",
        )


def test_changed_document_cannot_activate_with_stale_clicked_value(editor):
    catalog, session, _, _, _, _, record, box = editor
    draft = _required(editor)
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, box("Alice Smith"), ClickTarget.FIELD, "author",
    )
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    catalog.authoring.dry_run(session, draft.draft_id)
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "DRAFT")
        page.insert_text((72, 105), "Author: Other Person")
        page.insert_text((72, 140), "End of record")
        document.save(record.original_path)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "clicker")


@pytest.mark.parametrize("box", [(float("nan"), 0, 1, 1), (-1, 0, 3, 3), (0, 0, 0, 0)])
def test_invalid_geometry_does_not_change_draft(editor, box):
    catalog, session, _, _, _, draft, _, _ = editor
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.select(session, draft.draft_id, 1, box, ClickTarget.REQUIRED, "draft_marker")
    assert catalog.authoring.edit(session, draft.draft_id, draft.definition) == draft


def test_other_case_cannot_open_the_paused_run(editor):
    catalog, session, _, run, _, _, _, _ = editor
    other = catalog.cases.create_case(session, "20-CVD-6145-590")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.begin(session, other.id, run.run_id, "WRONG_CASE", catalog.doc_type.name)


def test_another_session_for_the_same_user_cannot_borrow_a_draft(editor):
    catalog, session, _, _, _, draft, _, _ = editor
    other = catalog.auth.login("clicker", "correct horse")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.page(other, draft.draft_id, 1)
    assert catalog.authoring.page(session, draft.draft_id, 1).png.startswith(b"\x89PNG")


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_cropped_page_point_coordinates_follow_rendering(editor, rotation):
    catalog, session, _, _, _, draft, record, _ = editor
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "DRAFT")
        page.insert_text((72, 105), "Drafted    on:   10/09/2026")
        page.set_cropbox(fitz.Rect(50, 50, 400, 400))
        page.set_rotation(rotation)
        bounds = page.search_for("DRAFT")[0] * page.rotation_matrix
        x, y = (bounds.x0 + bounds.x1) / 2, (bounds.y0 + bounds.y1) / 2
        document.save(record.original_path)
    rendered = catalog.authoring.page(session, draft.draft_id, 1)
    assert rendered.width == rendered.height == 350
    selected = catalog.authoring.select(
        session, draft.draft_id, 1, (x, y, x, y), ClickTarget.REQUIRED, "draft_marker",
    )
    assert selected.definition.required[0].text == "DRAFT"


def test_removing_a_mistaken_clicked_field_removes_its_expectation(editor):
    catalog, session, _, _, _, _, _, box = editor
    draft = _required(editor)
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, box("Alice Smith"), ClickTarget.FIELD, "author",
    )
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    catalog.authoring.dry_run(session, draft.draft_id)
    edited = catalog.authoring.edit(session, draft.draft_id, replace(draft.definition, extractors=(), fields=()))
    assert edited.self_tests == () and edited.confirmed_version is None
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "clicker")
    assert catalog.authoring.confirm(session, draft.draft_id, "clicker").version == 2


def test_retaining_an_altered_clicked_extractor_keeps_its_failed_test(editor):
    catalog, session, _, _, _, _, _, box = editor
    draft = _required(editor)
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, box("Alice Smith"), ClickTarget.FIELD, "author",
    )
    edited = catalog.authoring.edit(
        session, draft.draft_id, replace(draft.definition, extractors=(("author", r"(DOES_NOT_MATCH)"),)),
    )
    assert len(edited.self_tests) == 1 and not edited.self_tests[0].passed
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.confirm(session, draft.draft_id, "clicker")


def test_unrelated_dehyphenation_does_not_block_anchor_or_field_clicks(editor):
    catalog, session, _, _, _, draft, record, _ = editor
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "An unrelated hyphen-")
        page.insert_text((72, 90), "ated line and soft\u00adhyphen text")
        page.insert_text((72, 125), "DRAFT")
        page.insert_text((72, 160), "Drafted    on:    10/09/2026")
        page.insert_text((72, 195), "End of document")
        draft_box = tuple(page.search_for("DRAFT")[0])
        date_box = tuple(page.search_for("10/09/2026")[0])
        document.save(record.original_path)
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, draft_box, ClickTarget.REQUIRED, "draft_marker",
    )
    assert draft.definition.required[0].text == "DRAFT"
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, date_box, ClickTarget.FIELD, "date_drafted",
    )
    assert draft.self_tests[0].passed and draft.self_tests[0].actual == "10/09/2026"


@pytest.mark.parametrize("failure_hook", ["_register_click_version", "_record_click_authored"])
@pytest.mark.parametrize("existing_version", [False, True])
def test_failed_click_registration_or_audit_rolls_back_the_whole_version(
    editor, monkeypatch, failure_hook, existing_version,
):
    catalog, session, case, _, _, _, _, _ = editor
    draft = _required(editor)
    previous = None
    if existing_version:
        catalog.rules.author(session, case.id, draft.definition, "clicker")
        previous = catalog.rules.activate(session, case.id, draft.definition.rule_id, "clicker")
    before_log = catalog.review.decision_log(session, case.id)
    original = getattr(catalog.rules, failure_hook)

    def fail_after_write(*args, **kwargs):
        original(*args, **kwargs)
        raise StorageError("injected_click_failure")

    monkeypatch.setattr(catalog.rules, failure_hook, fail_after_write)
    with pytest.raises(StorageError, match="injected_click_failure"):
        catalog.authoring.confirm(session, draft.draft_id, "clicker")
    assert catalog.review.decision_log(session, case.id) == before_log
    if previous is None:
        assert catalog.rules.rules(session, case.id) == []
        with pytest.raises(UnknownRuleError):
            catalog.rules.activate(session, case.id, draft.definition.rule_id, "clicker")
    else:
        assert catalog.rules.history(session, case.id, draft.definition.rule_id) == [previous]
        assert catalog.rules.get_rule(session, case.id, previous.rule_id) == previous
    version = 2 if existing_version else 1
    if isinstance(catalog.rules, ProductionRuleLibrary):
        assert catalog.rules._db.execute(
            "SELECT COUNT(*) FROM catalog_click_authoring WHERE case_id = ? AND rule_id = ? AND version = ?",
            (case.id, draft.definition.rule_id, version),
        ).fetchone()[0] == 0
    else:
        assert (case.id, draft.definition.rule_id, version) not in catalog.rules._click_versions
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "clicker")
    monkeypatch.setattr(catalog.rules, failure_hook, original)
    saved = catalog.authoring.confirm(session, draft.draft_id, "clicker")
    assert saved.version == version
    with pytest.raises(RuleStateError):
        catalog.rules.activate(session, case.id, saved.rule_id, "clicker")


def test_click_version_marker_and_logs_are_invisible_until_transaction_commit(editor, monkeypatch):
    catalog, session, case, _, _, _, _, _ = editor
    if not isinstance(catalog.rules, ProductionRuleLibrary):
        return
    draft = _required(editor)
    database = catalog.rules._db.execute("PRAGMA database_list").fetchone()[2]
    original = catalog.rules._record_click_authored

    def observe_before_commit(*args, **kwargs):
        original(*args, **kwargs)
        with sqlite3.connect(database) as observer:
            for table in ("catalog_rules", "catalog_click_authoring", "catalog_decision_log"):
                assert observer.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE case_id = ? AND rule_id = ?",
                    (case.id, draft.definition.rule_id),
                ).fetchone()[0] == 0

    monkeypatch.setattr(catalog.rules, "_record_click_authored", observe_before_commit)
    saved = catalog.authoring.confirm(session, draft.draft_id, "clicker")
    with sqlite3.connect(database) as observer:
        for table in ("catalog_rules", "catalog_click_authoring"):
            assert observer.execute(
                f"SELECT COUNT(*) FROM {table} WHERE case_id = ? AND rule_id = ?",
                (case.id, saved.rule_id),
            ).fetchone()[0] == 1
        assert observer.execute(
            "SELECT COUNT(*) FROM catalog_decision_log WHERE case_id = ? AND rule_id = ?",
            (case.id, saved.rule_id),
        ).fetchone()[0] == 2
