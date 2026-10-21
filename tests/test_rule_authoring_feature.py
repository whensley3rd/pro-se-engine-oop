"""Feature regressions for PDF clicks and exact-version lifecycle gates."""

from dataclasses import replace

import fitz
import pytest

from contracts import (
    ClickTarget,
    LogAction,
    Resolution,
    RuleAuthoringError,
    RuleStateError,
    RuleStatus,
    RunStatus,
    SourceContext,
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
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    assert len(catalog.authoring.dry_run(session, draft.draft_id).matches) == 2
    catalog.authoring.activate(session, draft.draft_id, "clicker")
    assert catalog.classifier.resolve(session, run.run_id, Resolution.RELOAD).run.status is RunStatus.COMPLETE
    assert catalog.review.inventory(session, case.id) == []


def test_failed_dry_run_invalidates_prior_success(editor, monkeypatch):
    catalog, session, _, _, _, _, _, _ = editor
    draft = _required(editor)
    catalog.authoring.confirm(session, draft.draft_id, "clicker")
    report = catalog.authoring.dry_run(session, draft.draft_id)
    original = catalog.rules.dry_run
    monkeypatch.setattr(catalog.rules, "dry_run", lambda *args, **kwargs: replace(report, new_conflicts=1))
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.dry_run(session, draft.draft_id)
    monkeypatch.setattr(catalog.rules, "dry_run", original)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "clicker")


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
