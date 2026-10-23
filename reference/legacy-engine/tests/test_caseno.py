"""Case-number canonical form and variant matching (spec-gate Q2)."""
from __future__ import annotations

import pytest

from app.caseno import case_no_regex, case_no_variants, normalize_case_no
from app.gmail_intake import build_query

CANONICAL = "20CVD006144-590"


@pytest.mark.parametrize("raw", [
    "20CVD006144-590", "20-CVD-006144-590", "20 cvd 006144-590", " 20-CVD-6144-590 ",
])
def test_every_rendering_normalizes_to_canonical(raw):
    assert normalize_case_no(raw) == CANONICAL


def test_county_is_not_invented_when_absent():
    assert normalize_case_no("20-CVD-6144") == "20CVD006144"


def test_unparseable_input_is_left_alone():
    assert normalize_case_no("  not a case no ") == "not a case no"
    assert normalize_case_no("") == ""


def test_variants_start_with_canonical_and_cover_known_forms():
    v = case_no_variants(CANONICAL)
    assert v[0] == CANONICAL
    for expected in ("20-CVD-006144-590", "20-CVD-6144", "20CVD6144", "20 CVD 006144", "20CVD006144"):
        assert expected in v
    assert len(v) == len(set(v))


def test_variants_of_non_case_number_is_as_typed():
    assert case_no_variants("discovery") == ["discovery"]
    assert case_no_variants("") == []


@pytest.mark.parametrize("text,expected", [
    ("Re: 20CVD006144-590 motion", True),
    ("20-CVD-6144", True),
    ("20 CVD 006144", True),
    ("20-CVD-006144-590", True),
    ("20CVD006144-591", False),     # different county = different case
    ("20CVD0061445", False),        # longer sequence
    ("x20CVD006144", False),        # glued to other text
    ("21CVD006144-590", False),     # different year
])
def test_regex_matches_every_variant_but_not_other_cases(text, expected):
    assert bool(case_no_regex(CANONICAL).search(text)) is expected


def test_regex_none_for_non_case_number():
    assert case_no_regex("hello") is None


def test_gmail_query_searches_every_variant():
    q = build_query(case_no=CANONICAL)
    assert q.startswith("(") and q.endswith(")")
    assert '"20CVD006144-590"' in q and '"20-CVD-6144"' in q and " OR " in q


def test_gmail_query_passes_keywords_through_unchanged():
    assert build_query(case_no="discovery motion") == "discovery motion"
