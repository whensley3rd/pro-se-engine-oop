"""Registry/rule loading and per-file matching (issue #6; REVISION_SPEC section 7 criteria 10-11)."""
from __future__ import annotations

import textwrap

import pytest

from app import catalog_config as cfg
from app.matching import (CONFLICT, INCOMPLETE, MATCHED, OCR_PROBLEM, UNKNOWN,
                          normalize_pages, ocr_quality, per_file_match)
from app.models import Settings
from app.registry import (CatalogLoadError, Vocabulary, load_registry, load_rule_file, load_rules)


@pytest.fixture(scope="module")
def vocab():
    return Vocabulary.from_csv(cfg.DEFAULT_VOCABULARY_CSV)


@pytest.fixture(scope="module")
def registry(vocab):
    return load_registry(cfg.DOC_TYPES_DIR, vocab)


@pytest.fixture
def settings():
    return Settings(plaintiff_name="Winston Hensley", defendant_name="Erika Cione",
                    plaintiff_counsel="pro se", plaintiff_firm="n/a",
                    defendant_counsel="Wesley White", defendant_firm="sole practitioner",
                    judge_name="Jena Culler", case_no="20CVD006144-590")


BOA_RULE = """
rule_id: {rid}
version: 1
rule_status: {status}
author: test
created: 2026-10-04
required_terms:
  - {{term: "Bank of America", anchor_class: institution_anchor}}
  - {{term: "Statement Period", anchor_class: period_anchor}}
  - {{term: "{{defendant_name}}", anchor_class: holder_anchor}}
forbidden_terms:
  - {{term: "{{plaintiff_name}}"}}
doc_type: bank_statement
fields:
  institution: "Bank of America"
  holder: Defendant
  account_type: checking
"""

STATEMENT = ("Bank of America\nAccount Holder: ERIKA CIONE\nStatement Period 01/01/2026 to 01/31/2026\n"
             "Account Number ending in 1234\n" + "transaction line item " * 40)


def write_rule(dirpath, rid="BOA_DEFENDANT_CHECKING", status="active", body=None):
    dirpath.mkdir(parents=True, exist_ok=True)
    (dirpath / f"{rid}.v1.yaml").write_text(body or BOA_RULE.format(rid=rid, status=status), encoding="utf-8")


def match(text, rules, registry, vocab, settings):
    return per_file_match(normalize_pages([text]), rules, registry, vocab, settings)


# ---- loading / validation ----------------------------------------------------------------

def test_valid_rule_loads_and_matches_one_file(tmp_path, registry, vocab, settings):
    write_rule(tmp_path)
    lib = load_rules(tmp_path, registry, vocab, settings)
    assert [r.rule_id for r in lib.rules] == ["BOA_DEFENDANT_CHECKING"]
    out = match(STATEMENT, lib.rules, registry, vocab, settings)
    assert out.status == MATCHED
    assert out.doc_type == "bank_statement" and out.family == "financial"
    assert out.fields["holder"] == "defendant"                      # party_ref stored lowercase
    assert out.fields["period_end"] == "2026-01-31"                  # default extractor + date normalization
    assert out.event_date == "2026-01-31" and out.event_date_basis == "statement_period_end"
    assert out.privilege_class == "financial_pii"
    assert {a.anchor_class for a in out.anchors} == {"institution_anchor", "period_anchor", "holder_anchor"}


def test_draft_and_retired_rules_do_not_classify(tmp_path, registry, vocab, settings):
    write_rule(tmp_path, "DRAFT_ONE", "draft")
    write_rule(tmp_path, "OLD_ONE", "retired")
    lib = load_rules(tmp_path, registry, vocab, settings)
    assert lib.rules == [] and len(lib.skipped) == 2


def test_highest_version_is_current(tmp_path, registry, vocab, settings):
    write_rule(tmp_path)
    v2 = BOA_RULE.format(rid="BOA_DEFENDANT_CHECKING", status="retired").replace("version: 1", "version: 2")
    (tmp_path / "BOA_DEFENDANT_CHECKING.v2.yaml").write_text(v2, encoding="utf-8")
    lib = load_rules(tmp_path, registry, vocab, settings)
    assert lib.rules == []                                 # v2 is current and retired
    assert any("superseded by v2" in why for _, why in lib.skipped)


def test_field_not_declared_by_doc_type_is_rejected_by_name(tmp_path, registry, vocab, settings):
    """REVISION_SPEC section 7 criterion 10."""
    write_rule(tmp_path, "BAD_FIELD", body=BOA_RULE.format(rid="BAD_FIELD", status="active") + "  surprise_field: x\n")
    with pytest.raises(CatalogLoadError) as e:
        load_rules(tmp_path, registry, vocab, settings)
    assert "surprise_field" in str(e.value)


def test_missing_minimum_anchor_class_is_rejected_by_name(tmp_path, registry, vocab, settings):
    """REVISION_SPEC section 7 criterion 11: three institution anchors, no period or holder anchor."""
    body = textwrap.dedent("""
        rule_id: WEAK
        version: 1
        rule_status: active
        required_terms:
          - {term: "Bank of America", anchor_class: institution_anchor}
          - {term: "Wells Fargo", anchor_class: institution_anchor}
        doc_type: bank_statement
        fields: {institution: "x", holder: defendant}
    """)
    write_rule(tmp_path, "WEAK", body=body)
    with pytest.raises(CatalogLoadError) as e:
        load_rules(tmp_path, registry, vocab, settings)
    assert "period_anchor" in str(e.value) and "holder_anchor" in str(e.value)


def test_empty_template_variable_blocks_the_rule(tmp_path, registry, vocab, settings):
    settings.defendant_name = ""
    write_rule(tmp_path)
    with pytest.raises(CatalogLoadError) as e:
        load_rules(tmp_path, registry, vocab, settings)
    assert "defendant_name" in str(e.value)


def test_more_than_six_required_terms_rejected(tmp_path, registry, vocab, settings):
    terms = "\n".join(f'  - {{term: "T{i}", anchor_class: party_anchor}}' for i in range(7))
    body = f"rule_id: TOO_MANY\nversion: 1\nrule_status: active\nrequired_terms:\n{terms}\ndoc_type: unknown_pending_review\nfields: {{}}\n"
    write_rule(tmp_path, "TOO_MANY", body=body)
    with pytest.raises(CatalogLoadError) as e:
        load_rules(tmp_path, registry, vocab, settings)
    assert "1-6" in str(e.value)


def test_rule_file_name_must_match_contents(tmp_path, registry, vocab, settings):
    (tmp_path / "WRONG_NAME.v1.yaml").write_text(BOA_RULE.format(rid="OTHER", status="active"), encoding="utf-8")
    with pytest.raises(CatalogLoadError):
        load_rules(tmp_path, registry, vocab, settings)


def test_dry_run_loader_accepts_draft(tmp_path, registry, vocab, settings):
    write_rule(tmp_path, "DRAFT_ONE", "draft")
    assert load_rule_file(tmp_path / "DRAFT_ONE.v1.yaml", registry, vocab, settings).status == "draft"


def test_registry_enum_ref_resolves(registry):
    assert registry.get("motion_draft").fields["motion_type"].enum_values == \
        registry.get("motion_filed").fields["motion_type"].enum_values


# ---- matching outcomes ---------------------------------------------------------------------

def test_zero_rules_is_unknown(registry, vocab, settings):
    out = match(STATEMENT, [], registry, vocab, settings)
    assert out.status == UNKNOWN and out.doc_type == "unknown_pending_review"


def test_forbidden_term_blocks_the_match(tmp_path, registry, vocab, settings):
    write_rule(tmp_path)
    lib = load_rules(tmp_path, registry, vocab, settings)
    out = match(STATEMENT + "\nJoint with Winston Hensley", lib.rules, registry, vocab, settings)
    assert out.status == UNKNOWN
    assert "forbidden term present" in out.rule_results[0].summary()


def test_partial_match_diagnostics_name_the_missing_term(tmp_path, registry, vocab, settings):
    write_rule(tmp_path)
    lib = load_rules(tmp_path, registry, vocab, settings)
    out = match("Bank of America Statement Period 01/01/2026 " + "x " * 300, lib.rules, registry, vocab, settings)
    assert out.status == UNKNOWN
    assert "matched 2/3" in out.rule_results[0].summary() and "Erika Cione" in out.rule_results[0].summary()


def test_two_matching_rules_is_conflict(tmp_path, registry, vocab, settings):
    write_rule(tmp_path, "RULE_ONE")
    write_rule(tmp_path, "RULE_TWO")
    lib = load_rules(tmp_path, registry, vocab, settings)
    out = match(STATEMENT, lib.rules, registry, vocab, settings)
    assert out.status == CONFLICT and out.conflicting_rule_ids == ["RULE_ONE", "RULE_TWO"]


def test_unfilled_required_field_is_incomplete(tmp_path, registry, vocab, settings):
    write_rule(tmp_path)
    lib = load_rules(tmp_path, registry, vocab, settings)
    no_period_end = STATEMENT.replace("Statement Period 01/01/2026 to 01/31/2026", "Statement Period unavailable")
    out = match(no_period_end, lib.rules, registry, vocab, settings)
    assert out.status == INCOMPLETE and out.missing_required_fields == ["period_end"]


def test_empty_text_is_ocr_problem_not_unknown(registry, vocab, settings):
    out = match("   \n", [], registry, vocab, settings)
    assert out.status == OCR_PROBLEM and out.ocr["ocr_quality_status"] == "EMPTY_TEXT" and out.ocr["needs_reocr"]


def test_ocr_gate_thresholds(settings):
    pages = normalize_pages(["x" * 300])
    assert ocr_quality(pages, settings)["ocr_quality_status"] == "LOW_TEXT"      # 50-500 chars total
    assert ocr_quality(normalize_pages(["x" * 600]), settings)["ocr_quality_status"] == "OK"
    assert ocr_quality(normalize_pages(["x" * 600] * 5 + [""] * 0), settings)["ocr_quality_status"] == "OK"
    assert ocr_quality(pages, settings, extraction_failed=True)["ocr_quality_status"] == "OCR_ERROR"


def test_matching_ignores_soft_hyphens_and_line_wraps(tmp_path, registry, vocab, settings):
    write_rule(tmp_path)
    lib = load_rules(tmp_path, registry, vocab, settings)
    wrapped = STATEMENT.replace("Statement Period", "State­ment\nPe-\nriod").replace("Bank of America", "BANK  OF\nAMERICA")
    assert match(wrapped, lib.rules, registry, vocab, settings).status == MATCHED


def test_word_boundary_is_default_and_substring_is_opt_in(tmp_path, registry, vocab, settings):
    body = textwrap.dedent("""
        rule_id: SUBSTR
        version: 1
        rule_status: active
        required_terms:
          - {term: "Amer", anchor_class: institution_anchor, match_mode: literal_substring}
          - {term: "Statement Period", anchor_class: period_anchor}
          - {term: "Erika Cione", anchor_class: holder_anchor}
        doc_type: bank_statement
        fields: {institution: "x", holder: defendant}
    """)
    write_rule(tmp_path, "SUBSTR", body=body)
    lib = load_rules(tmp_path, registry, vocab, settings)
    assert match(STATEMENT, lib.rules, registry, vocab, settings).status == MATCHED
    strict = body.replace("match_mode: literal_substring", "match_mode: literal_word_boundary")
    write_rule(tmp_path, "SUBSTR", body=strict)
    assert match(STATEMENT, load_rules(tmp_path, registry, vocab, settings).rules,
                 registry, vocab, settings).status == UNKNOWN


def test_case_no_template_matches_every_rendering(tmp_path, registry, vocab, settings):
    body = textwrap.dedent("""
        rule_id: MOTIONS_THIS_CASE
        version: 1
        rule_status: active
        required_terms:
          - {term: "GENERAL COURT OF JUSTICE", anchor_class: court_caption}
          - {term: "{case_no}", anchor_class: case_anchor}
          - {term: "MOTION", anchor_class: filing_kind_anchor}
          - {term: "FILED", anchor_class: filed_stamp_anchor}
        doc_type: motion_filed
        fields: {court: "NC District Court", case_no: "{case_no}", motion_type: other}
    """)
    write_rule(tmp_path, "MOTIONS_THIS_CASE", body=body)
    lib = load_rules(tmp_path, registry, vocab, settings)
    doc = ("GENERAL COURT OF JUSTICE\nFILED 10/22/2025\nFile No. 20-CVD-6144\nDefendant\nMOTION TO STRIKE\n"
           + "text " * 120)
    out = match(doc, lib.rules, registry, vocab, settings)
    assert out.status == MATCHED
    assert out.rule is not None and out.fields["case_no"] == "20CVD006144-590"
    assert out.fields["filed_date"] == "2025-10-22" and out.fields["filer"] == "defendant"
    other_case = doc.replace("20-CVD-6144", "20-CVD-6144-591")
    assert match(other_case, lib.rules, registry, vocab, settings).status == UNKNOWN


def test_possible_combined_pdf_flag(registry, vocab, settings):
    text = "x " * 300 + "20CVD006144-590 and later 21CVD000999-590"
    assert match(text, [], registry, vocab, settings).possible_combined_pdf is True
    assert match("x " * 300 + "20CVD006144-590 and 20-CVD-6144", [], registry, vocab, settings).possible_combined_pdf is False
