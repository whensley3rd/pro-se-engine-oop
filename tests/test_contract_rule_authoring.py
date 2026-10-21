"""The same pause-time click-authoring contract against mock and production."""

from dataclasses import FrozenInstanceError, replace
from hashlib import sha256

import fitz
import pytest

from contracts import (
    ClickTarget,
    LogAction,
    MatchStatus,
    PauseReason,
    Resolution,
    RuleAuthoring,
    RuleAuthoringError,
    RuleDefinition,
    RuleStateError,
    RuleStatus,
    RuleTerm,
    RunStatus,
    SessionExpiredError,
    SourceContext,
)
from tests.catalog_helpers import FILLED


@pytest.fixture
def paused(catalog, tmp_path, request):
    catalog.auth.register("author", "correct horse")
    session = catalog.auth.login("author", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    for name, date in (("first.pdf", "10/09/2026"), ("second.pdf", "10/10/2026")):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((72, 72), "DRAFT")
            page.insert_text((72, 105), f"Drafted on: {date}")
            page.insert_text((72, 140), "End of document")
            page.insert_textbox(
                fitz.Rect(72, 180, 520, 700),
                "Synthetic document body for the existing OCR quality gate. " * 14,
            )
            page.set_rotation(getattr(request, "param", 0))
            pdf.save(root / name)
    originals = {p: sha256(p.read_bytes()).digest() for p in root.iterdir()}
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    run = catalog.classifier.start(session, case.id)
    result = catalog.classifier.step(session, run.run_id)
    assert result.pause.reason is PauseReason.NO_RULE_MATCHED
    yield catalog, session, case, run.run_id, result.pause, originals
    assert all(sha256(p.read_bytes()).digest() == digest for p, digest in originals.items())


def _begin(paused, rule_id="CLICK"):
    catalog, session, case, run_id, _, _ = paused
    return catalog.authoring.begin(session, case.id, run_id, rule_id, catalog.doc_type.name)


def _box(paused, text):
    catalog, session, case, _, pause, _ = paused
    record = catalog.intake.get_file(session, case.id, pause.file_id)
    with fitz.open(record.original_path) as pdf:
        rect = pdf[0].search_for(text)[0] * pdf[0].rotation_matrix
        return tuple(rect)


def _required(paused, draft):
    catalog, session, *_ = paused
    return catalog.authoring.select(
        session, draft.draft_id, 1, _box(paused, "DRAFT"),
        ClickTarget.REQUIRED, catalog.doc_type.minimum_anchor_classes[0],
    )


def test_click_authoring_lifecycle_and_explicit_reload(paused):
    catalog, session, case, run_id, pause, _ = paused
    assert isinstance(catalog.authoring, RuleAuthoring)
    assert catalog.classifier.pause(session, run_id) == pause
    draft = _begin(paused)
    with pytest.raises(FrozenInstanceError):
        draft.file_id = "changed"
    page = catalog.authoring.page(session, draft.draft_id, 1)
    assert page.png.startswith(b"\x89PNG")
    assert page.width > 0 and page.height > 0 and page.page_count == 1
    draft = _required(paused, draft)
    assert draft.definition.required[0].text == "DRAFT"
    assert catalog.rules.rules(session, case.id) == []
    saved = catalog.authoring.confirm(session, draft.draft_id, "author")
    assert saved.status is RuleStatus.DRAFT
    with pytest.raises(RuleStateError):
        catalog.rules.activate(session, case.id, saved.rule_id, "author")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "author")
    report = catalog.authoring.dry_run(session, draft.draft_id)
    assert report.version == saved.version
    assert len(report.matches) == 2
    active = catalog.authoring.activate(session, draft.draft_id, "author")
    assert active.status is RuleStatus.ACTIVE
    assert catalog.classifier.pause(session, run_id) == pause
    assert catalog.review.inventory(session, case.id) == []
    clicks = [
        e for e in catalog.review.decision_log(session, case.id)
        if e.action is LogAction.RULE_AUTHORED_CLICK
    ]
    assert len(clicks) == 1
    assert clicks[0].rule_id == saved.rule_id and clicks[0].rule_version == saved.version
    result = catalog.classifier.resolve(session, run_id, Resolution.RELOAD)
    assert result.run.status is RunStatus.COMPLETE
    assert dict(result.run.counts).get(MatchStatus.MATCHED, 0) == 2
    assert catalog.review.inventory(session, case.id) == []


def test_field_regex_self_test_and_reuse_only_in_rule(paused):
    catalog, session, case, run_id, pause, _ = paused
    draft = _required(paused, _begin(paused))
    text = pause.text_pages[0]
    date = "10/09/2026" if "10/09/2026" in text else "10/10/2026"
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, _box(paused, date), ClickTarget.FIELD, "date_drafted",
    )
    check = draft.self_tests[0]
    assert check.field == "date_drafted" and check.expected == date
    assert check.actual == date and check.passed
    pattern = dict(draft.definition.extractors)["date_drafted"]
    assert pattern and date not in pattern, "extractor must not hard-code the clicked value"
    catalog.authoring.confirm(session, draft.draft_id, "author")
    report = catalog.authoring.dry_run(session, draft.draft_id)
    assert report.extractor_success_rate == 1
    assert all(dict(m.extractor_success)["date_drafted"] for m in report.matches)
    assert catalog.classifier.pause(session, run_id) == pause
    assert not catalog.rules.rules(session, case.id, RuleStatus.ACTIVE)


def test_edit_retests_fields_and_invalidates_confirmation(paused):
    catalog, session, _, _, pause, _ = paused
    draft = _required(paused, _begin(paused))
    date = "10/09/2026" if "10/09/2026" in pause.text_pages[0] else "10/10/2026"
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, _box(paused, date),
        ClickTarget.FIELD, "date_drafted",
    )
    changed = replace(draft.definition, extractors=(("date_drafted", r"(NEVER_MATCHES)"),))
    edited = catalog.authoring.edit(session, draft.draft_id, changed)
    assert not all(t.passed for t in edited.self_tests)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.confirm(session, draft.draft_id, "author")


def test_new_edit_requires_new_confirmation_and_dry_run(paused):
    catalog, session, *_ = paused
    draft = _required(paused, _begin(paused))
    catalog.authoring.confirm(session, draft.draft_id, "author")
    catalog.authoring.dry_run(session, draft.draft_id)
    edited = catalog.authoring.edit(session, draft.draft_id, replace(draft.definition, notes="Reviewed"))
    assert edited.confirmed_version is None
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "author")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.dry_run(session, draft.draft_id)
    saved = catalog.authoring.confirm(session, draft.draft_id, "author")
    assert saved.version == 2
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "author")


def test_new_external_version_cannot_use_old_dry_run(paused):
    catalog, session, case, *_ = paused
    draft = _required(paused, _begin(paused))
    catalog.authoring.confirm(session, draft.draft_id, "author")
    catalog.authoring.dry_run(session, draft.draft_id)
    catalog.rules.author(session, case.id, replace(draft.definition, notes="new version"), "author")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.activate(session, draft.draft_id, "author")


def test_target_validation_and_forbidden_term(paused):
    catalog, session, *_ = paused
    draft = _begin(paused)
    for target, name, box in (
        (ClickTarget.REQUIRED, "not_an_anchor", _box(paused, "DRAFT")),
        (ClickTarget.FIELD, "not_a_field", _box(paused, "DRAFT")),
        (ClickTarget.REQUIRED, "draft_marker", (0, 0, 1, 1)),
    ):
        with pytest.raises(RuleAuthoringError):
            catalog.authoring.select(session, draft.draft_id, 1, box, target, name)
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, _box(paused, "End of document"), ClickTarget.FORBIDDEN,
    )
    assert draft.definition.forbidden[0].text == "End of document"
    assert not draft.definition.forbidden[0].anchor_class


@pytest.mark.parametrize("paused", [90, 180, 270], indirect=True)
def test_rotated_render_coordinates_select_the_clicked_word(paused):
    catalog, session, *_ = paused
    draft = _begin(paused)
    x0, y0, x1, y1 = _box(paused, "DRAFT")
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, (x, y, x, y),
        ClickTarget.REQUIRED, catalog.doc_type.minimum_anchor_classes[0],
    )
    assert draft.definition.required[0].text == "DRAFT"


def test_incomplete_pause_can_author_a_replacement_extractor(paused):
    catalog, session, case, old_run_id, _, _ = paused
    catalog.classifier.resolve(session, old_run_id, Resolution.ABORT)
    doc_type = catalog.registry.get(session, "bank_statement")
    definition = RuleDefinition(
        "FIX_INCOMPLETE", doc_type.name,
        tuple(RuleTerm("DRAFT", anchor) for anchor in doc_type.minimum_anchor_classes),
        fields=(("institution", "Example Bank"), ("holder", "defendant")),
        extractors=(("period_end", r"(NOT_A_DATE)"),),
    )
    catalog.rules.author(session, case.id, definition, "author")
    catalog.rules.activate(session, case.id, definition.rule_id, "author")
    run = catalog.classifier.start(session, case.id)
    pause = catalog.classifier.step(session, run.run_id).pause
    assert pause.reason is PauseReason.INCOMPLETE
    context = catalog, session, case, run.run_id, pause, paused[-1]
    draft = catalog.authoring.begin(session, case.id, run.run_id, definition.rule_id, doc_type.name)
    draft = catalog.authoring.edit(session, draft.draft_id, definition)
    date = "10/09/2026" if "10/09/2026" in pause.text_pages[0] else "10/10/2026"
    draft = catalog.authoring.select(
        session, draft.draft_id, 1, _box(context, date), ClickTarget.FIELD, "period_end",
    )
    catalog.authoring.confirm(session, draft.draft_id, "author")
    report = catalog.authoring.dry_run(session, draft.draft_id)
    assert report.extractor_success_rate == 1
    catalog.authoring.activate(session, draft.draft_id, "author")
    assert catalog.classifier.pause(session, run.run_id) == pause
    result = catalog.classifier.resolve(session, run.run_id, Resolution.RELOAD)
    assert result.run.status is RunStatus.COMPLETE
    assert dict(result.run.counts)[MatchStatus.MATCHED] == 2


def test_draft_identity_cannot_change(paused):
    catalog, session, *_ = paused
    draft = _begin(paused)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.edit(session, draft.draft_id, replace(draft.definition, rule_id="OTHER"))
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.edit(session, draft.draft_id, replace(draft.definition, doc_type="bank_statement"))


def test_aborted_pause_rejects_authoring(paused):
    catalog, session, case, run_id, *_ = paused
    draft = _required(paused, _begin(paused))
    catalog.classifier.resolve(session, run_id, Resolution.ABORT)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.begin(session, case.id, run_id, "OTHER", catalog.doc_type.name)
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.confirm(session, draft.draft_id, "author")


def test_run_cannot_be_borrowed_from_another_case(paused):
    catalog, session, _, run_id, *_ = paused
    other_case = catalog.cases.create_case(session, "21-CVD-1234-590")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.begin(session, other_case.id, run_id, "OTHER", catalog.doc_type.name)


def test_conflict_pause_is_not_click_authoring_input(paused):
    catalog, session, case, old_run_id, *_ = paused
    catalog.classifier.resolve(session, old_run_id, Resolution.ABORT)
    doc_type = catalog.registry.get(session, "bank_statement")
    for rule_id in ("CONFLICT_ONE", "CONFLICT_TWO"):
        definition = RuleDefinition(
            rule_id, doc_type.name,
            tuple(RuleTerm("DRAFT", anchor) for anchor in doc_type.minimum_anchor_classes),
            fields=(("institution", "Example Bank"), ("holder", "defendant"), ("period_end", "2026-10-09")),
        )
        catalog.rules.author(session, case.id, definition, "author")
        catalog.rules.activate(session, case.id, rule_id, "author")
    run = catalog.classifier.start(session, case.id)
    pause = catalog.classifier.step(session, run.run_id).pause
    assert pause.reason is PauseReason.CONFLICT
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.begin(session, case.id, run.run_id, "OTHER", doc_type.name)


def test_ocr_pause_is_not_click_authoring_input(paused, tmp_path):
    catalog, session, case, *_ = paused
    root = tmp_path / "unreadable"
    root.mkdir()
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.save(root / "empty.pdf")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    record = next(r for r in catalog.intake.files(session, case.id) if r.original_filename == "empty.pdf")
    run = catalog.classifier.start(session, case.id, [record.file_id])
    pause = catalog.classifier.step(session, run.run_id).pause
    assert pause.reason is PauseReason.OCR_PROBLEM
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.begin(session, case.id, run.run_id, "OTHER", catalog.doc_type.name)


def test_draft_session_isolation_and_expiry(paused):
    catalog, session, *_ = paused
    draft = _begin(paused)
    catalog.auth.register("other", "correct horse")
    other = catalog.auth.login("other", "correct horse")
    with pytest.raises(RuleAuthoringError):
        catalog.authoring.page(other, draft.draft_id, 1)
    catalog.auth.logout(session)
    for call in (
        lambda: catalog.authoring.doc_types(session),
        lambda: catalog.authoring.page(session, draft.draft_id, 1),
        lambda: catalog.authoring.edit(session, draft.draft_id, RuleDefinition("X", "X", ())),
        lambda: catalog.authoring.confirm(session, draft.draft_id, "author"),
        lambda: catalog.authoring.dry_run(session, draft.draft_id),
        lambda: catalog.authoring.activate(session, draft.draft_id, "author"),
    ):
        with pytest.raises(SessionExpiredError):
            call()
