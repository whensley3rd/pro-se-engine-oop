"""Text- and name-based detection helpers in app.intake.

Every heavy dependency in intake.py (fitz, docx, openpyxl, pptx) is imported
inside the function that needs it, so this module tests bare on the stdlib.

Note on dates: _detect_date_from_name derives max_year from date.today(), so
two-digit-year cases near the present shift every January. Test years here are
pinned well below the current year.
"""
from __future__ import annotations

import pytest

from app import intake
from app.models import Settings


@pytest.fixture
def settings():
    return Settings(plaintiff_name="Winston Hensley", defendant_name="Cione")


class TestDetectPartyFromText:
    def test_plaintiff_by_full_name(self, settings):
        assert intake.detect_party_from_text("Filed by Winston Hensley", settings) == "Plaintiff"

    def test_defendant_by_name(self, settings):
        assert intake.detect_party_from_text("Statement for Cione", settings) == "Defendant"

    def test_plaintiff_wins_when_both_names_appear(self, settings):
        # Shared documents (joint statements, captions) must not read as Defendant.
        text = "Winston Hensley v. Cione"
        assert intake.detect_party_from_text(text, settings) == "Plaintiff"

    def test_last_name_alone_matches(self, settings):
        assert intake.detect_party_from_text("re: Hensley matter", settings) == "Plaintiff"

    def test_short_last_names_do_not_match_on_their_own(self):
        # The len(last) > 2 gate stops two-letter names matching everywhere.
        s = Settings(plaintiff_name="Jo Ng", defendant_name="")
        assert intake.detect_party_from_text("ng is a common substring", s) == ""

    def test_folder_hint_is_a_fallback_only(self, settings):
        assert intake.detect_party_from_text("", settings, r"C:\docs\Defendant Files\x.pdf") == "Defendant"

    def test_folder_hint_normalizes_separators_and_underscores(self, settings):
        assert intake.detect_party_from_text("", settings, r"C:\x\winston_hensley\a.pdf") == "Plaintiff"

    def test_returns_empty_when_nothing_matches(self, settings):
        assert intake.detect_party_from_text("unrelated text", settings) == ""


class TestDetectTypeFromName:
    @pytest.mark.parametrize(
        "name,expected",
        [
            ("register of actions", "docket"),
            ("hearing transcript", "hearing_transcript"),
            ("notice of hearing", "hearing_notice"),
            ("2023 w2", "financial_unknown_w2"),
            ("1040 filing", "financial_unknown_tax"),
            ("bank statement march", "financial_unknown_bank"),
            ("paystub april", "financial_unknown_paystub"),
            ("motion to compel", "motion_received"),
            ("consent order", "order"),
            ("subpoena duces tecum", "discovery_served"),
            ("interrogatories set one", "discovery_received"),
            ("nothing recognizable here", "unknown"),
        ],
    )
    def test_keyword_rules(self, name, expected):
        assert intake._detect_type_from_name(name, ".pdf") == expected

    def test_caller_must_lowercase_first(self):
        # The rule table is all-lowercase and the function does not fold case.
        assert intake._detect_type_from_name("MOTION", ".pdf") == "unknown"
        assert intake._detect_type_from_name("motion", ".pdf") == "motion_received"

    def test_screenshot_messages_shadows_the_generic_screenshot_rule(self):
        # Both rules list 'screenshot'; the messages rule is first, so the
        # generic one is only reachable via 'collage'/'photo'.
        assert intake._detect_type_from_name("screenshot", ".png") == "screenshot_messages"
        assert intake._detect_type_from_name("photo collage", ".png") == "screenshot"

    def test_first_match_wins_across_rules(self):
        # 'transcript' precedes 'hearing' in the table.
        assert intake._detect_type_from_name("hearing transcript", ".pdf") == "hearing_transcript"


class TestDetectDateFromText:
    def test_month_name_format_preferred(self):
        assert intake.detect_date_from_text("Signed March 7, 2018") == "2018-03-07"

    def test_iso_numeric(self):
        assert intake.detect_date_from_text("dated 2018-03-07 hereby") == "2018-03-07"

    def test_us_numeric(self):
        assert intake.detect_date_from_text("dated 3/7/2018 hereby") == "2018-03-07"

    def test_year_outside_sane_range_rejected(self):
        assert intake.detect_date_from_text("1/1/1899") == ""

    def test_loose_pattern_stays_excluded(self):
        # _DATE_PATTERNS[3] is deliberately not searched (the [:3] slice), so a
        # bare "Foo 12, 2018" must not be read as a date.
        assert intake.detect_date_from_text("Exhibit 12, 2018 attached") == ""

    def test_no_date_returns_empty(self):
        assert intake.detect_date_from_text("no dates in this text") == ""


class TestBankAndAccount:
    def test_bank_name(self):
        assert intake.detect_bank_name_from_text("BANK OF AMERICA statement") == "Bank of America"

    def test_chase_aliases_collapse(self):
        assert intake.detect_bank_name_from_text("chase bank") == "Chase"
        assert intake.detect_bank_name_from_text("jpmorgan") == "Chase"

    def test_unknown_bank_is_empty(self):
        assert intake.detect_bank_name_from_text("Some Credit Union") == ""

    def test_account_combines_bank_and_last_four(self):
        got = intake.detect_account_from_text("Wells Fargo account number 1234567890")
        assert got.startswith("Wells Fargo Acct-")

    def test_account_without_bank_returns_acct_only(self):
        assert intake.detect_account_from_text("account number 1234567890").startswith("Acct-")

    def test_no_signal_returns_empty(self):
        assert intake.detect_account_from_text("nothing here") == ""


class TestCaseNumberAndDescription:
    def test_detects_and_uppercases_case_number(self):
        assert intake._detect_case_no("filed in 20cvd006144 today") == "20CVD006144"

    def test_optional_three_digit_suffix(self):
        assert intake._detect_case_no("20CVD006144-590") == "20CVD006144-590"

    def test_no_case_number_returns_empty(self):
        assert intake._detect_case_no("no number here") == ""

    def test_clean_desc_strips_dates_and_case_numbers(self):
        assert intake.clean_desc("2018-03-07 Motion to Compel 20CVD006144") == "Motion to Compel"

    def test_clean_desc_strips_copy_counters_and_separators(self):
        assert intake.clean_desc("Motion_to-Compel (1)") == "Motion to Compel"

    def test_clean_desc_falls_back_to_document(self):
        assert intake.clean_desc("2018") == "Document"


class TestMakePatternKey:
    """The second argument is a path to a FILE; the hint is its parent directory."""

    def test_word_order_does_not_change_the_key(self):
        a = intake.make_pattern_key("alpha bravo charlie delta", r"C:\docs\f\x.pdf")
        b = intake.make_pattern_key("delta charlie bravo alpha", r"C:\docs\f\x.pdf")
        assert a == b

    def test_parent_folder_changes_the_key(self):
        a = intake.make_pattern_key("alpha bravo charlie delta", r"C:\docs\folder-one\x.pdf")
        b = intake.make_pattern_key("alpha bravo charlie delta", r"C:\docs\folder-two\x.pdf")
        assert a != b

    def test_bare_filename_yields_no_folder_hint(self):
        assert intake.make_pattern_key("alpha bravo", "one.pdf") == intake.make_pattern_key(
            "alpha bravo", "two.pdf"
        )

    def test_stopwords_are_excluded_from_the_fingerprint(self):
        assert intake.make_pattern_key("alpha bravo") == intake.make_pattern_key(
            "alpha bravo plaintiff defendant court case"
        )

    def test_key_is_stable_across_calls(self):
        args = ("statement of account balance", r"C:\docs\bank\s.pdf")
        assert intake.make_pattern_key(*args) == intake.make_pattern_key(*args)
