"""Contract tests for ``RuleLibrary``."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
import yaml

from contracts import (
    MAX_REQUIRED_TERMS,
    MIN_REQUIRED_TERMS,
    AppError,
    DryRunReport,
    InvalidRuleError,
    LogAction,
    Rule,
    RuleDefinition,
    RuleError,
    RuleStateError,
    RuleStatus,
    RuleTerm,
    SessionExpiredError,
    SourceContext,
    StorageError,
    UnknownRuleError,
)
from src.features.rules import ProductionRuleLibrary
from tests.catalog_helpers import FILLED, definition as _definition


@pytest.fixture
def logged_in(catalog):
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    return catalog, session, case


@pytest.fixture
def corpus(logged_in, tmp_path: Path):
    catalog, session, case = logged_in
    root = tmp_path / "originals"
    root.mkdir()
    (root / "match.txt").write_text("Alpha and beta appear here.\n", encoding="utf-8")
    (root / "miss.txt").write_text("Only alpha appears here.\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    return {r.original_filename: r for r in catalog.intake.files(session, case.id)}


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (RuleError, InvalidRuleError, UnknownRuleError, RuleStateError):
        assert issubclass(exc, AppError)
    assert InvalidRuleError(("x",)).problems == ("x",)


def test_term_limits():
    assert MIN_REQUIRED_TERMS == 1 and MAX_REQUIRED_TERMS == 6


def test_rule_is_frozen_and_exposes_rule_id():
    d = RuleDefinition("R1", "bank_statement", (RuleTerm("x", "institution_anchor"),))
    from datetime import datetime, timezone

    r = Rule(d, 1, RuleStatus.DRAFT, datetime.now(timezone.utc), "alice")
    assert r.rule_id == "R1"
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.version = 2  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# author / versions / lifecycle
# --------------------------------------------------------------------------- #


def test_author_creates_draft_version_one(logged_in):
    catalog, session, case = logged_in
    rule = catalog.rules.author(session, case.id, _definition(catalog), "alice")
    assert isinstance(rule, Rule)
    assert (rule.version, rule.status, rule.created_by) == (1, RuleStatus.DRAFT, "alice")
    assert rule.created_at.tzinfo is not None
    assert catalog.rules.get_rule(session, case.id, "TEST_RULE") == rule
    assert catalog.rules.rules(session, case.id) == [rule]
    assert catalog.rules.rules(session, case.id, status=RuleStatus.ACTIVE) == []
    assert any(e.action is LogAction.RULE_AUTHORED for e in catalog.review.decision_log(session, case.id))


def test_reauthoring_adds_a_version_and_keeps_history(logged_in):
    catalog, session, case = logged_in
    v1 = catalog.rules.author(session, case.id, _definition(catalog), "alice")
    v2 = catalog.rules.author(session, case.id, _definition(catalog, words=("alpha", "gamma")), "alice")
    assert v2.version == 2 and v2.status is RuleStatus.DRAFT
    assert catalog.rules.get_rule(session, case.id, "TEST_RULE") == v2
    assert catalog.rules.history(session, case.id, "TEST_RULE") == [v1, v2]
    assert any(e.action is LogAction.RULE_MODIFIED for e in catalog.review.decision_log(session, case.id))


def test_activate_then_retire(logged_in):
    catalog, session, case = logged_in
    catalog.rules.author(session, case.id, _definition(catalog), "alice")
    with pytest.raises(RuleStateError):
        catalog.rules.retire(session, case.id, "TEST_RULE", "alice", "not active yet")
    active = catalog.rules.activate(session, case.id, "TEST_RULE", "alice")
    assert active.status is RuleStatus.ACTIVE
    assert catalog.rules.rules(session, case.id, status=RuleStatus.ACTIVE) == [active]
    with pytest.raises(RuleStateError):
        catalog.rules.activate(session, case.id, "TEST_RULE", "alice")

    v2 = catalog.rules.author(session, case.id, _definition(catalog, words=("alpha", "gamma")), "alice")
    assert v2.status is RuleStatus.DRAFT
    assert catalog.rules.rules(session, case.id, status=RuleStatus.ACTIVE) == [active], "v1 stays active until v2 is activated"
    v2_active = catalog.rules.activate(session, case.id, "TEST_RULE", "alice")
    history = catalog.rules.history(session, case.id, "TEST_RULE")
    assert [r.status for r in history] == [RuleStatus.RETIRED, RuleStatus.ACTIVE]

    retired = catalog.rules.retire(session, case.id, "TEST_RULE", "alice", "no longer needed")
    assert retired.status is RuleStatus.RETIRED and retired.retired_reason == "no longer needed"
    assert retired.retired_at is not None
    assert retired.version == v2_active.version
    assert any(e.action is LogAction.RULE_RETIRED for e in catalog.review.decision_log(session, case.id))


def test_unknown_rule_rejected(logged_in):
    catalog, session, case = logged_in
    for call in (
        lambda: catalog.rules.get_rule(session, case.id, "NOPE"),
        lambda: catalog.rules.history(session, case.id, "NOPE"),
        lambda: catalog.rules.activate(session, case.id, "NOPE", "alice"),
        lambda: catalog.rules.retire(session, case.id, "NOPE", "alice", "x"),
        lambda: catalog.rules.dry_run(session, case.id, "NOPE"),
    ):
        with pytest.raises(UnknownRuleError):
            call()


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #


def _problems(catalog, session, case_id, definition) -> tuple[str, ...]:
    with pytest.raises(InvalidRuleError) as info:
        catalog.rules.author(session, case_id, definition, "alice")
    assert catalog.rules.rules(session, case_id) == [], "nothing stored on failure"
    return info.value.problems


def test_unknown_doc_type_rejected_by_name(logged_in):
    catalog, session, case = logged_in
    d = dataclasses.replace(_definition(catalog), doc_type="no_such_type")
    assert any("no_such_type" in p for p in _problems(catalog, session, case.id, d))


def test_required_term_count_limits(logged_in):
    catalog, session, case = logged_in
    base = _definition(catalog)
    assert _problems(catalog, session, case.id, dataclasses.replace(base, required=()))
    too_many = base.required + tuple(
        RuleTerm(f"extra {i}", base.required[0].anchor_class) for i in range(MAX_REQUIRED_TERMS + 1)
    )
    assert _problems(catalog, session, case.id, dataclasses.replace(base, required=too_many))


def test_missing_minimum_anchor_class_rejected_by_name(logged_in):
    catalog, session, case = logged_in
    base = _definition(catalog)
    missing = catalog.doc_type.minimum_anchor_classes[0]
    required = tuple(RuleTerm(t.text, "") if t.anchor_class == missing else t for t in base.required)
    problems = _problems(catalog, session, case.id, dataclasses.replace(base, required=required))
    assert any(missing in p for p in problems)


def test_undeclared_field_rejected_by_name(logged_in):
    catalog, session, case = logged_in
    d = dataclasses.replace(_definition(catalog), fields=(("not_a_field", "x"),))
    assert any("not_a_field" in p for p in _problems(catalog, session, case.id, d))


def test_empty_template_variable_blocks_the_rule(logged_in):
    catalog, session, case = logged_in
    base = _definition(catalog)
    templated = dataclasses.replace(
        base, required=(RuleTerm("{plaintiff_name}", base.required[0].anchor_class),) + base.required[1:]
    )
    catalog.rules.author(session, case.id, templated, "alice")  # resolves while settings are filled
    catalog.cases.update_settings(session, case.id, dataclasses.replace(FILLED, plaintiff_name=""))
    with pytest.raises(InvalidRuleError) as info:
        catalog.rules.author(session, case.id, dataclasses.replace(templated, rule_id="OTHER"), "alice")
    assert any("plaintiff_name" in p for p in info.value.problems)


# --------------------------------------------------------------------------- #
# dry_run
# --------------------------------------------------------------------------- #


def test_dry_run_reports_matches_and_writes_nothing(logged_in, corpus):
    catalog, session, case = logged_in
    catalog.rules.author(session, case.id, _definition(catalog), "alice")
    report = catalog.rules.dry_run(session, case.id, "TEST_RULE")
    assert isinstance(report, DryRunReport)
    assert (report.rule_id, report.version) == ("TEST_RULE", 1)
    assert report.files_checked == 2
    assert [m.file_id for m in report.matches] == [corpus["match.txt"].file_id]
    (match,) = report.matches
    assert match.anchors and all(a.page >= 1 for a in match.anchors)
    assert match.already_matched_by == () and report.new_conflicts == 0
    assert report.extractor_success_rate is None
    assert catalog.review.proposals(session, case.id, status=None) == []
    assert catalog.rules.get_rule(session, case.id, "TEST_RULE").status is RuleStatus.DRAFT


def test_dry_run_flags_conflicts_with_active_rules(logged_in, corpus):
    catalog, session, case = logged_in
    catalog.rules.author(session, case.id, _definition(catalog, rule_id="FIRST"), "alice")
    catalog.rules.activate(session, case.id, "FIRST", "alice")
    catalog.rules.author(session, case.id, _definition(catalog, rule_id="SECOND"), "alice")
    report = catalog.rules.dry_run(session, case.id, "SECOND", [corpus["match.txt"].file_id])
    assert report.files_checked == 1
    assert report.matches[0].already_matched_by == ("FIRST",)
    assert report.new_conflicts == 1


def test_word_boundary_is_default(logged_in, corpus, tmp_path):
    catalog, session, case = logged_in
    extra = tmp_path / "more"
    extra.mkdir()
    (extra / "substring.txt").write_text("alphabet betamax\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(extra), SourceContext.LOCAL_DISK)
    catalog.rules.author(session, case.id, _definition(catalog), "alice")
    report = catalog.rules.dry_run(session, case.id, "TEST_RULE")
    assert [m.file_id for m in report.matches] == [corpus["match.txt"].file_id]


def test_logged_out_session_rejected(logged_in):
    catalog, session, case = logged_in
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        catalog.rules.rules(session, case.id)
    with pytest.raises(SessionExpiredError):
        catalog.rules.author(session, case.id, _definition(catalog), "alice")


def _yaml_folder(catalog, case) -> Path:
    database = Path(catalog.rules._db.execute("PRAGMA database_list").fetchone()[2])
    return database.with_name(f"{database.stem}-rules") / case.case_number


def test_rules_are_yaml_files_and_a_hand_written_version_is_read(logged_in):
    catalog, session, case = logged_in
    if not isinstance(catalog.rules, ProductionRuleLibrary):
        return
    catalog.rules.author(session, case.id, _definition(catalog, rule_id="BY_HAND"), "alice")
    catalog.rules.activate(session, case.id, "BY_HAND", "alice")
    folder = _yaml_folder(catalog, case)
    first = yaml.safe_load((folder / "BY_HAND.v1.yaml").read_text(encoding="utf-8"))
    assert first["status"] == "active"

    second = {name: first[name] for name in ("rule_id", "doc_type", "required")}
    second.update(version=2, status="draft", notes="typed by hand")
    (folder / "BY_HAND.v2.yaml").write_text(yaml.safe_dump(second), encoding="utf-8")
    rule = catalog.rules.get_rule(session, case.id, "BY_HAND")
    assert (rule.version, rule.status, rule.definition.notes) == (2, RuleStatus.DRAFT, "typed by hand")

    catalog.rules._db.execute("DELETE FROM catalog_rules")
    catalog.rules._db.commit()
    assert [r.version for r in catalog.rules.history(session, case.id, "BY_HAND")] == [1, 2]

    (folder / "BY_HAND.v2.yaml").write_text("status: [", encoding="utf-8")
    with pytest.raises(StorageError):
        catalog.rules.rules(session, case.id)


@pytest.mark.parametrize("rule_id", ["../escape", "a/b", "trailing."])
def test_a_rule_id_that_cannot_name_a_file_is_refused(logged_in, rule_id):
    catalog, session, case = logged_in
    if not isinstance(catalog.rules, ProductionRuleLibrary):
        return
    with pytest.raises(InvalidRuleError):
        catalog.rules.author(session, case.id, _definition(catalog, rule_id=rule_id), "alice")


def test_a_stored_version_cannot_be_changed_by_editing_its_file(logged_in):
    catalog, session, case = logged_in
    if not isinstance(catalog.rules, ProductionRuleLibrary):
        return
    catalog.rules.author(session, case.id, _definition(catalog, rule_id="KEPT"), "alice")
    path = _yaml_folder(catalog, case) / "KEPT.v1.yaml"
    original = path.read_text(encoding="utf-8")

    path.write_text(original.replace("status: draft", "status: active"), encoding="utf-8")
    assert catalog.rules.get_rule(session, case.id, "KEPT").status is RuleStatus.DRAFT
    assert "status: draft" in path.read_text(encoding="utf-8")

    changed = yaml.safe_load(original)
    changed["notes"] = "edited in place"
    path.write_text(yaml.safe_dump(changed), encoding="utf-8")
    with pytest.raises(StorageError):
        catalog.rules.rules(session, case.id)

    path.write_text(original, encoding="utf-8")
    changed.update(version=2, status="active")
    (path.parent / "KEPT.v2.yaml").write_text(yaml.safe_dump(changed), encoding="utf-8")
    with pytest.raises(StorageError):
        catalog.rules.rules(session, case.id)
