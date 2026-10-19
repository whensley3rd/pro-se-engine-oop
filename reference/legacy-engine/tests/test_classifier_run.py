"""The run loop: pause-on-unknown, proposals only, reload/backfill, abort, resume (issue #6).

REVISION_SPEC section 7 criteria 9 (classifier cannot write Doc_Inventory) and 12
(pauses on the first UNKNOWN when run with no matching rules).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import fitz
import pytest

from app import catalog_config as cfg
from app.classifier import (ABORT, RELOAD, SKIP, ClassifierRun, RunStartError, format_pause)
from app.models import Settings
from app.proposals import DECISION_SHEET, FILE_SHEET, ProposalStore
from tests.test_classifier_core import BOA_RULE

STATEMENT = ("Bank of America\nAccount Holder: ERIKA CIONE\nStatement Period 01/01/2026 to 01/31/2026\n"
             "Account Number ending in 1234\n" + "transaction line item " * 40)
OTHER = "Completely unrelated memo about lunch. " * 30


def make_pdf(path: Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_textbox(fitz.Rect(40, 40, 560, 780), text, fontsize=9)
    doc.save(path)
    doc.close()


@pytest.fixture
def settings():
    return Settings(plaintiff_name="Winston Hensley", defendant_name="Erika Cione",
                    plaintiff_counsel="pro se", plaintiff_firm="n/a", defendant_counsel="Wesley White",
                    defendant_firm="sole practitioner", judge_name="Jena Culler", case_no="20CVD006144-590")


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "pdfs"
    root.mkdir()
    make_pdf(root / "a.pdf", OTHER)
    make_pdf(root / "b.pdf", OTHER + " second")
    make_pdf(root / "c.pdf", OTHER + " third")
    (root / "notes.txt").write_text("not a pdf")
    return root


def new_run(tmp_path, settings, corpus, handler, resume=""):
    case = tmp_path / "cases" / "20-CVD-6144"
    store = ProposalStore(case / cfg.PROPOSALS_WORKBOOK_NAME)
    run = ClassifierRun("20-CVD-6144", settings, corpus, "local_disk", store, case / cfg.RULES_SUBDIR,
                        cfg.DOC_TYPES_DIR, cfg.DEFAULT_VOCABULARY_CSV, handler, out=lambda m: None,
                        resume_run_id=resume)
    return run, store, case


def write_boa_rule(case):
    (case / "rules").mkdir(parents=True, exist_ok=True)
    (case / "rules" / "BOA_DEFENDANT_CHECKING.v1.yaml").write_text(
        BOA_RULE.format(rid="BOA_DEFENDANT_CHECKING", status="active"), encoding="utf-8")


def test_zero_rules_pauses_on_the_first_file(tmp_path, settings, corpus):
    """REVISION_SPEC section 7 criterion 12: the pause IS the acceptance test."""
    calls = []

    def handler(payload):
        calls.append(payload)
        return ABORT

    run, store, _ = new_run(tmp_path, settings, corpus, handler)
    run.start()
    result = run.run()
    assert len(calls) == 1 and calls[0].position == 1 and calls[0].total == 3
    assert calls[0].state.outcome.status == "UNKNOWN"
    assert result.status == "ABORTED" and result.paused_at == 1
    assert [r["match_status"] for r in store.proposals()] == ["UNKNOWN"]     # nothing past file 1 was touched


def test_skip_every_unknown_records_unknown_pending_review_only(tmp_path, settings, corpus):
    run, store, _ = new_run(tmp_path, settings, corpus, lambda p: SKIP)
    run.start()
    result = run.run()
    assert result.status == "COMPLETE" and result.processed == 3
    rs = store.proposals()
    assert len(rs) == 3
    assert {r["match_status"] for r in rs} == {"UNKNOWN"}
    assert {r["proposed_doc_type"] for r in rs} == {"unknown_pending_review"}
    assert {r["review_status"] for r in rs} == {"PENDING"}
    assert all(r["proposal_id"].startswith("P") and r["proposal_run_id"] == run.run_id for r in rs)
    log = store._rows(DECISION_SHEET)
    assert len(log) == 3 and {d["to_value"] for d in log} == {"UNKNOWN_PENDING_REVIEW"}


def test_pause_display_has_the_seven_items_in_order(tmp_path, settings, corpus):
    shown = []
    run, _, _ = new_run(tmp_path, settings, corpus, lambda p: shown.append(format_pause(p)) or ABORT)
    run.start()
    run.run()
    text = shown[0]
    assert text.splitlines()[1].startswith("PAUSED at file 1 of 3")
    positions = [text.index(f"{n}. ") for n in range(1, 8)]
    assert positions == sorted(positions)
    assert "a.pdf" in text and "never used to classify" in text
    assert "No rules are loaded" in text
    assert "   1: " in text                                              # line-numbered text


def test_reload_after_adding_a_rule_matches_current_file_and_backfills(tmp_path, settings, corpus):
    make_pdf(corpus / "a.pdf", OTHER)                 # skipped as UNKNOWN first
    make_pdf(corpus / "b.pdf", STATEMENT)             # pauses; owner authors a rule and reloads
    make_pdf(corpus / "c.pdf", STATEMENT + " again")
    n = {"i": 0}
    case = tmp_path / "cases" / "20-CVD-6144"

    def handler(payload):
        n["i"] += 1
        if payload.state.file.original_filename == "a.pdf":
            return SKIP
        if n["i"] == 2:
            write_boa_rule(case)
            return RELOAD
        return ABORT

    run, store, _ = new_run(tmp_path, settings, corpus, handler)
    run.start()
    result = run.run()
    assert result.status == "COMPLETE"
    latest = {}
    for r in store.proposals():
        latest[r["file_id"]] = r
    assert sorted(r["match_status"] for r in latest.values()) == ["MATCHED", "MATCHED", "UNKNOWN"]
    matched = [r for r in latest.values() if r["match_status"] == "MATCHED"]
    assert {r["proposed_rule_id"] for r in matched} == {"BOA_DEFENDANT_CHECKING"}
    assert {r["proposal_cluster_id"] for r in matched} == {"C0001"}
    assert json.loads(matched[0]["proposed_fields_json"])["holder"] == "defendant"


def test_backfill_is_append_only_and_logged(tmp_path, settings, corpus):
    make_pdf(corpus / "a.pdf", STATEMENT)             # skipped first (no rules), matches after reload
    make_pdf(corpus / "b.pdf", OTHER)
    make_pdf(corpus / "c.pdf", OTHER + " c")
    case = tmp_path / "cases" / "20-CVD-6144"
    n = {"i": 0}

    def handler(payload):
        n["i"] += 1
        if n["i"] == 1:
            return SKIP
        if n["i"] == 2:
            write_boa_rule(case)
            return RELOAD
        return SKIP

    run, store, _ = new_run(tmp_path, settings, corpus, handler)
    run.start()
    run.run()
    a_rows = [r for r in store.proposals() if r["file_id"] == "F000001"]
    assert [r["match_status"] for r in a_rows] == ["UNKNOWN", "MATCHED"]       # original row kept, new row added
    assert "supersedes" in a_rows[1]["review_warnings_json"]
    assert "reclassify" in [d["action"] for d in store._rows(DECISION_SHEET)]


def test_failed_reload_changes_nothing_and_pauses_again(tmp_path, settings, corpus):
    case = tmp_path / "cases" / "20-CVD-6144"
    seen = []

    def handler(payload):
        seen.append(payload.state.outcome.status)
        if len(seen) == 1:
            (case / "rules").mkdir(parents=True, exist_ok=True)
            (case / "rules" / "BROKEN.v1.yaml").write_text(
                "rule_id: BROKEN\nversion: 1\nrule_status: active\ndoc_type: nope\nrequired_terms: []\n",
                encoding="utf-8")
            return RELOAD
        return ABORT

    run, store, _ = new_run(tmp_path, settings, corpus, handler)
    run.start()
    result = run.run()
    assert seen == ["UNKNOWN", "UNKNOWN"] and result.status == "ABORTED"
    assert run.rules == []                                    # a broken library is never partially loaded


def test_empty_template_variable_is_a_hard_stop_before_any_file_is_read(tmp_path, settings, corpus):
    settings.judge_name = ""
    touched = []
    run, store, case = new_run(tmp_path, settings, corpus, lambda p: touched.append(p) or SKIP)
    with pytest.raises(RunStartError) as e:
        run.start()
    assert "judge_name" in str(e.value) and touched == []
    assert store._rows(FILE_SHEET) == []                      # no file was inventoried either


def test_non_pdf_files_are_deferred_not_classified(tmp_path, settings, corpus):
    run, store, _ = new_run(tmp_path, settings, corpus, lambda p: SKIP)
    report = run.start()
    assert "3 PDF(s) in scope; 1 non-PDF" in " ".join(report)
    run.run()
    assert "notes.txt" not in [r["original_filename"] for r in store._rows(FILE_SHEET)]


def test_ocr_problem_pauses_and_is_not_presented_as_unknown(tmp_path, settings):
    root = tmp_path / "scans"
    root.mkdir()
    make_pdf(root / "blank.pdf", " ")
    shown = []
    run, store, _ = new_run(tmp_path, settings, root, lambda p: shown.append(p) or SKIP)
    run.start()
    run.run()
    assert shown[0].state.outcome.status == "OCR_PROBLEM"
    assert "OCR appears to have failed" in shown[0].reason
    r = store.proposals()[0]
    assert r["match_status"] == "OCR_PROBLEM" and r["needs_reocr"] == "TRUE"


def test_resume_pauses_again_on_the_file_it_was_aborted_at(tmp_path, settings, corpus):
    first, store, _ = new_run(tmp_path, settings, corpus, lambda p: ABORT)
    first.start()
    r1 = first.run()
    assert r1.status == "ABORTED"
    seen = []
    second, _, _ = new_run(tmp_path, settings, corpus, lambda p: seen.append(p.position) or SKIP, resume=r1.run_id)
    second.start()
    second.run()
    assert len(seen) == 3 and second.run_id == r1.run_id       # the aborted-at file was never resolved
    rows = store.proposals()
    assert len(rows) == 4 and "was aborted at this file" in rows[1]["review_warnings_json"]


def test_resume_skips_files_resolved_before_the_abort(tmp_path, settings, corpus):
    answers = iter([SKIP, ABORT])
    first, store, _ = new_run(tmp_path, settings, corpus, lambda p: next(answers))
    first.start()
    r1 = first.run()
    assert r1.status == "ABORTED" and r1.paused_at == 2
    seen = []
    second, _, _ = new_run(tmp_path, settings, corpus, lambda p: seen.append(p.position) or SKIP, resume=r1.run_id)
    second.start()
    second.run()
    assert len(seen) == 2                                      # the skipped file is not re-asked


def test_no_code_path_writes_the_inventory_sheet():
    """REVISION_SPEC section 7 criterion 9, as a source scan."""
    quoted = re.compile(r"[\"']Doc_Inventory[\"']")
    offenders = [str(p) for p in Path(cfg.REPO_ROOT, "app").rglob("*.py")
                 if quoted.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_matcher_never_reads_a_filename_or_confidence():
    """Code identifiers only (docstrings may say what the module does not do)."""
    import ast
    tree = ast.parse(Path(cfg.REPO_ROOT, "app", "matching.py").read_text(encoding="utf-8"))
    idents = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            idents.add(node.id)
        elif isinstance(node, ast.Attribute):
            idents.add(node.attr)
        elif isinstance(node, ast.arg):
            idents.add(node.arg)
    banned = [i for i in idents if any(b in i.lower() for b in ("filename", "confidence", "folder", "path"))]
    assert banned == []
