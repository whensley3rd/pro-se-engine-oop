"""Contract and production tests for ``CaseLedger``: the Excel master ledger."""

from __future__ import annotations

import dataclasses
import sqlite3
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from contracts import (
    CATALOG_SHEETS,
    LEDGER_FILENAME,
    CaseNotFoundError,
    LedgerIssueCode,
    LedgerLockedError,
    LedgerNotConfiguredError,
    LedgerSheetError,
    LedgerTemplateError,
    Resolution,
    SessionExpiredError,
    SourceContext,
)
from tests.catalog_helpers import FILLED, activate

_EVENT_SHEETS = ("Misconduct", "Active Cases")


def _original(path: Path) -> Path:
    book = Workbook()
    book.active.title = _EVENT_SHEETS[0]
    for name in _EVENT_SHEETS:
        sheet = book[name] if name in book.sheetnames else book.create_sheet(name)
        sheet["A1"] = "Date"
        sheet["A1"].font = Font(bold=True)
        sheet["B1"] = "=1+1"
        sheet.column_dimensions["A"].width = 31
    book.save(path)
    return path


def _event_cells(path: Path) -> list:
    book = load_workbook(path)
    return [
        (name, c.coordinate, c.value, c.font.bold, book[name].column_dimensions["A"].width)
        for name in _EVENT_SHEETS
        for row in book[name].iter_rows()
        for c in row
    ]


@pytest.fixture
def filed(ledger_services, tmp_path: Path):
    """A case with one promoted inventory row and both ledger paths set."""
    catalog, ledger = ledger_services
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    original = _original(tmp_path / "original.xlsx")
    settings = dataclasses.replace(
        FILLED, original_ledger_path=str(original), working_ledger_path=str(tmp_path / "out")
    )
    catalog.cases.update_settings(session, case.id, settings)
    root = tmp_path / "originals"
    root.mkdir()
    (root / "match.txt").write_text("alpha beta\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    activate(catalog, session, case.id)
    run = catalog.classifier.start(session, case.id)
    catalog.classifier.step(session, run.run_id)
    proposal = catalog.review.proposals(session, case.id)[0]
    catalog.review.promote(session, case.id, proposal.proposal_id, "alice")
    return catalog, ledger, session, case, original, tmp_path / "out" / LEDGER_FILENAME


def test_sync_is_idempotent_and_reports_the_path(filed):
    _catalog, ledger, session, case, _original_path, working = filed
    assert ledger.status(session, case.id).exists is False
    first = ledger.sync(session, case.id)
    assert first.created and first.path == str(working) and first.written > 0
    again = ledger.sync(session, case.id)
    assert not again.created and again.written == again.read_back == 0 and not again.issues
    assert ledger.status(session, case.id).pending == 0


def test_errors(filed):
    catalog, ledger, session, case, original, _working = filed
    with pytest.raises(CaseNotFoundError):
        ledger.sync(session, 999)
    settings = catalog.cases.settings(session, case.id)
    catalog.cases.update_settings(session, case.id, dataclasses.replace(settings, working_ledger_path=""))
    with pytest.raises(LedgerNotConfiguredError):
        ledger.sync(session, case.id)
    catalog.cases.update_settings(session, case.id, dataclasses.replace(settings, original_ledger_path=""))
    with pytest.raises(LedgerNotConfiguredError):
        ledger.sync(session, case.id)
    original.unlink()
    catalog.cases.update_settings(session, case.id, settings)
    with pytest.raises(LedgerTemplateError):
        ledger.sync(session, case.id)
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        ledger.sync(session, case.id)


# --------------------------------------------------------------------------- #
# Production: the workbook itself
# --------------------------------------------------------------------------- #


@pytest.fixture
def production(filed, request):
    if request.node.callspec.params.get("ledger_services") == "mock":
        pytest.skip("the mock writes no workbook")
    catalog, ledger, session, case, original, working = filed
    ledger.sync(session, case.id)
    return filed


def _edit(working: Path, sheet: str, column: str, value: object, row: int = 2) -> None:
    book = load_workbook(working)
    ws = book[sheet]
    ws.cell(row, [c.value for c in ws[1]].index(column) + 1).value = value
    book.save(working)


def test_working_copy_adds_catalog_sheets_and_leaves_the_rest(production):
    _catalog, _ledger, _session, _case, original, working = production
    names = load_workbook(working).sheetnames
    assert names[: len(_EVENT_SHEETS)] == list(_EVENT_SHEETS)
    assert set(CATALOG_SHEETS) <= set(names)
    assert _event_cells(working) == _event_cells(original)
    assert load_workbook(original).sheetnames == list(_EVENT_SHEETS)


def test_cache_is_rebuilt_from_the_workbook(production, tmp_path: Path):
    catalog, ledger, session, case, _original_path, _working = production
    before = (
        catalog.review.inventory(session, case.id),
        catalog.review.proposals(session, case.id, status=None),
        catalog.review.decision_log(session, case.id),
        catalog.intake.files(session, case.id),
    )
    assert before[0]
    with sqlite3.connect(tmp_path / "cases.db") as db:
        for table in ("catalog_inventory", "catalog_proposals", "catalog_decision_log", "intake_files", "ledger_sync"):
            db.execute(f"DELETE FROM {table}")
    report = ledger.sync(session, case.id)
    assert report.read_back > 0
    assert (
        catalog.review.inventory(session, case.id),
        catalog.review.proposals(session, case.id, status=None),
        catalog.review.decision_log(session, case.id),
        catalog.intake.files(session, case.id),
    ) == before


def test_an_excel_edit_survives_and_is_logged(production):
    catalog, ledger, session, case, _original_path, working = production
    _edit(working, "Doc_Inventory", "status", "withdrawn")
    report = ledger.sync(session, case.id)
    assert report.read_back == 1 and not report.issues
    assert catalog.review.inventory(session, case.id)[0].status == "withdrawn"
    assert catalog.review.decision_log(session, case.id)[-1].actor == "workbook"
    assert ledger.sync(session, case.id).read_back == 0


def test_an_unacceptable_excel_value_is_reported_and_kept(production):
    catalog, ledger, session, case, _original_path, working = production
    before = catalog.review.inventory(session, case.id)
    _edit(working, "Doc_Inventory", "event_date", "not a date")
    report = ledger.sync(session, case.id)
    assert [(i.sheet, i.code) for i in report.issues] == [("Doc_Inventory", LedgerIssueCode.INVALID)]
    assert catalog.review.inventory(session, case.id) == before


def test_a_log_edit_is_restored(production):
    catalog, ledger, session, case, _original_path, working = production
    before = catalog.review.decision_log(session, case.id)
    _edit(working, "Decision_Log", "actor", "someone else")
    report = ledger.sync(session, case.id)
    assert [i.code for i in report.issues] == [LedgerIssueCode.RESTORED]
    assert catalog.review.decision_log(session, case.id) == before


def test_an_open_workbook_is_not_overwritten(production):
    catalog, ledger, session, case, _original_path, working = production
    proposal = catalog.review.inventory(session, case.id)[0]
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("UPDATE catalog_inventory SET custodian = '', status = 'withdrawn'")
    held = working.with_name("~$" + working.name)
    held.write_text("lock", encoding="utf-8")
    stored = working.read_bytes()
    with pytest.raises(LedgerLockedError):
        ledger.sync(session, case.id)
    assert working.read_bytes() == stored and proposal.doc_id
    held.unlink()
    assert ledger.sync(session, case.id).written == 1
    assert list(working.parent.iterdir()) == [working]


def test_text_starting_with_equals_stays_text(production):
    catalog, ledger, session, case, _original_path, working = production
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("UPDATE catalog_inventory SET modified_by = '=SUM(1,2)'")
    ledger.sync(session, case.id)
    sheet = load_workbook(working)["Doc_Inventory"]
    cell = sheet.cell(2, [c.value for c in sheet[1]].index("modified_by") + 1)
    assert cell.value == "=SUM(1,2)" and cell.data_type == "s"


def test_another_cases_workbook_is_refused(production):
    _catalog, ledger, session, case, _original_path, working = production
    book = load_workbook(working)
    for row in book["Settings"].iter_rows():
        if row[0].value == "_case":
            row[1].value = "99CVD000001"
    book.save(working)
    with pytest.raises(LedgerSheetError):
        ledger.sync(session, case.id)


def test_content_that_saving_would_drop_is_refused(filed, request):
    if request.node.callspec.params.get("ledger_services") == "mock":
        pytest.skip("the mock writes no workbook")
    _catalog, ledger, session, case, original, working = filed
    with zipfile.ZipFile(original, "a") as package:
        package.writestr("xl/drawings/drawing1.xml", "<xml/>")
    with pytest.raises(LedgerTemplateError):
        ledger.sync(session, case.id)
    assert not working.exists()


def test_the_original_is_never_the_working_copy(production):
    catalog, ledger, session, case, original, working = production
    stored = original.read_bytes()
    settings = catalog.cases.settings(session, case.id)
    catalog.cases.update_settings(session, case.id, dataclasses.replace(settings, working_ledger_path=str(original)))
    with pytest.raises(LedgerTemplateError):
        ledger.sync(session, case.id)
    assert original.read_bytes() == stored


def test_an_existing_workbook_that_sync_did_not_make_is_left_alone(production, tmp_path: Path):
    catalog, ledger, session, case, _original_path, _working = production
    other = _original(tmp_path / "other.xlsx")
    stored = other.read_bytes()
    settings = catalog.cases.settings(session, case.id)
    catalog.cases.update_settings(session, case.id, dataclasses.replace(settings, working_ledger_path=str(other)))
    with pytest.raises(LedgerSheetError):
        ledger.sync(session, case.id)
    assert other.read_bytes() == stored


def test_a_deprecated_value_survives_a_rebuild_but_cannot_be_newly_assigned(production, tmp_path: Path):
    catalog, ledger, session, case, _original_path, working = production
    used = catalog.review.inventory(session, case.id)[0].doc_type
    spare = next(v.value for v in catalog.vocabulary.entries(session, case.id, "doc_type") if v.value != used)
    for value in (used, spare):
        catalog.vocabulary.deprecate(session, case.id, "doc_type", value, "old", "alice")
    ledger.sync(session, case.id)
    before = catalog.review.inventory(session, case.id)
    with sqlite3.connect(tmp_path / "cases.db") as db:
        db.execute("DELETE FROM catalog_inventory")
        db.execute("DELETE FROM ledger_sync WHERE sheet = 'Doc_Inventory'")
    assert not ledger.sync(session, case.id).issues
    assert catalog.review.inventory(session, case.id) == before
    _edit(working, "Doc_Inventory", "doc_type", spare)
    assert [i.code for i in ledger.sync(session, case.id).issues] == [LedgerIssueCode.INVALID]


@pytest.mark.parametrize(("sheet", "column"), [("Doc_Inventory", "status"), ("Runs", "status"),
                                               ("Intake_Batches", "source_context")])
def test_a_misspelled_status_is_not_imported(production, sheet, column):
    _catalog, ledger, session, case, _original_path, working = production
    _edit(working, sheet, column, "actve")
    report = ledger.sync(session, case.id)
    code = LedgerIssueCode.RESTORED if sheet in ("Runs", "Intake_Batches") else LedgerIssueCode.INVALID
    assert [(i.sheet, i.code) for i in report.issues] == [(sheet, code)]
    assert report.read_back == 0


def test_a_failed_sync_imports_no_settings(production):
    catalog, ledger, session, case, _original_path, working = production
    book = load_workbook(working)
    for row in book["Settings"].iter_rows():
        if row[0].value == "judge_name":
            row[1].value = "Someone Else"
    book.save(working)
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("UPDATE catalog_inventory SET status = 'withdrawn'")
    held = working.with_name("~$" + working.name)
    held.write_text("lock", encoding="utf-8")
    with pytest.raises(LedgerLockedError):
        ledger.sync(session, case.id)
    assert catalog.cases.settings(session, case.id).judge_name == FILLED.judge_name
    held.unlink()
    assert not ledger.sync(session, case.id).issues
    assert catalog.cases.settings(session, case.id).judge_name == "Someone Else"
    assert ledger.status(session, case.id).pending == 0


@pytest.mark.parametrize(("sheet", "column"), [
    ("Vocabulary", "added_date"), ("Rules", "created_at"), ("Rules", "definition_json"), ("Runs", "started_at"),
    ("Intake_Batches", "finished_at"), ("File_Inventory", "intake_date"), ("Doc_Proposals", "proposed_at"),
])
def test_a_value_the_app_could_not_read_back_is_not_imported(production, sheet, column):
    catalog, ledger, session, case, _original_path, working = production
    _edit(working, sheet, column, "not-a-date")
    report = ledger.sync(session, case.id)
    code = LedgerIssueCode.RESTORED if sheet in ("Runs", "Rules", "Intake_Batches") else LedgerIssueCode.INVALID
    assert [(i.sheet, i.code) for i in report.issues] == [(sheet, code)]
    assert catalog.vocabulary.entries(session, case.id) and catalog.rules.rules(session, case.id)
    assert catalog.classifier.runs(session, case.id) and catalog.intake.batches(session, case.id)


def test_files_beside_the_workbook_are_left_alone(production):
    catalog, ledger, session, case, _original_path, working = production
    other = working.with_name(f".{working.stem}.saving.xlsx")
    other.write_bytes(b"mine")
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("UPDATE catalog_inventory SET status = 'withdrawn'")
    ledger.status(session, case.id)
    ledger.sync(session, case.id)
    assert other.read_bytes() == b"mine"
    assert sorted(p.name for p in working.parent.iterdir()) == sorted((other.name, working.name))


@pytest.mark.parametrize(("sheet", "column", "value"), [
    ("Doc_Inventory", "parent_file_id", "F999999"), ("Doc_Inventory", "promoted_from_proposal_id", "P999999"),
    ("Doc_Inventory", "parent_doc_id", "D999999"), ("Doc_Proposals", "file_id", "F999999"),
    ("Doc_Proposals", "run_id", "R9999"), ("File_Inventory", "batch_id", "999"), ("Runs", "file_ids_json", '["F999999"]'),
])
def test_a_reference_to_nothing_is_not_imported(production, sheet, column, value):
    _catalog, ledger, session, case, _original_path, working = production
    _edit(working, sheet, column, value)
    report = ledger.sync(session, case.id)
    code = LedgerIssueCode.RESTORED if sheet in ("Runs", "Intake_Batches") else LedgerIssueCode.INVALID
    assert [(i.sheet, i.code) for i in report.issues] == [(sheet, code)]
    assert report.read_back == 0


@pytest.mark.parametrize("cursor", [-2, 99])
def test_a_run_cursor_outside_its_files_is_refused(production, cursor):
    catalog, ledger, session, case, _original_path, working = production
    _edit(working, "Runs", "cursor", cursor)
    assert [i.code for i in ledger.sync(session, case.id).issues] == [LedgerIssueCode.RESTORED]
    _edit(working, "Runs", "cursor", cursor)
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("DELETE FROM catalog_runs")
        db.execute("DELETE FROM ledger_sync WHERE sheet = 'Runs'")
    report = ledger.sync(session, case.id)
    assert ("Runs", LedgerIssueCode.INVALID) in [(i.sheet, i.code) for i in report.issues]
    assert catalog.classifier.runs(session, case.id) == []


@pytest.mark.parametrize("keep_sequence", [True, False])
def test_a_reseeded_vocabulary_does_not_block_the_workbook(production, keep_sequence):
    catalog, ledger, session, case, _original_path, working = production
    spare = catalog.vocabulary.entries(session, case.id, "issue_tag") or catalog.vocabulary.entries(session, case.id)
    catalog.vocabulary.deprecate(session, case.id, spare[0].field_name, spare[0].value, "old", "alice")
    ledger.sync(session, case.id)
    before = catalog.vocabulary.entries(session, case.id)
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("DELETE FROM catalog_vocabulary")
        db.execute("DELETE FROM ledger_sync WHERE sheet = 'Vocabulary'")
        if not keep_sequence:
            db.execute("DELETE FROM sqlite_sequence WHERE name = 'catalog_vocabulary'")
    catalog.vocabulary.entries(session, case.id)  # reseeds the defaults
    assert not ledger.sync(session, case.id).issues
    assert sorted(catalog.vocabulary.entries(session, case.id), key=repr) == sorted(before, key=repr)
    assert load_workbook(working)["Vocabulary"].max_row == len(before) + 1
    assert ledger.status(session, case.id).pending == 0


@pytest.mark.parametrize("keep_sequence", [True, False])
@pytest.mark.parametrize("keep_digests", [True, False])
def test_rules_rebuilt_from_their_files_do_not_duplicate_in_the_workbook(production, keep_sequence, keep_digests):
    catalog, ledger, session, case, _original_path, working = production
    first = catalog.rules.rules(session, case.id)[0]
    catalog.rules.author(session, case.id, dataclasses.replace(first.definition, rule_id="AAA_SECOND"), "alice")
    ledger.sync(session, case.id)
    rows = load_workbook(working)["Rules"].max_row
    with sqlite3.connect(working.parent.parent / "cases.db") as db:
        db.execute("DELETE FROM catalog_rules")
        if not keep_digests:
            db.execute("DELETE FROM ledger_sync WHERE sheet = 'Rules'")
        if not keep_sequence:
            db.execute("DELETE FROM sqlite_sequence WHERE name = 'catalog_rules'")
    catalog.rules.rules(session, case.id)  # re-read from YAML under new ids
    assert [i for i in ledger.sync(session, case.id).issues if i.sheet == "Rules"] == []
    assert load_workbook(working)["Rules"].max_row == rows
    assert len(catalog.rules.rules(session, case.id)) == 2
    assert ledger.status(session, case.id).pending == 0
