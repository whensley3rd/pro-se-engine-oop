"""Change-detection hashes on CaseRecord.

These digests are what the scraper diffs against to decide whether a docket
changed, so a silent change in the hashing convention would either miss real
docket activity or report phantom changes on every run.
"""
from __future__ import annotations

import dataclasses
import hashlib

import pytest

from app.models import CaseRecord, Settings

HASHED_FIELDS = ["case_number", "style", "case_type", "status", "filed_date", "location", "judge"]


def make_case(**overrides) -> CaseRecord:
    base = dict(
        id=None, search_id=1, case_number="20CVD006144", style="Hensley v. Cione",
        case_type="Civil District", status="Active", filed_date="2020-06-01",
        location="Mecklenburg", judge="Culler",
    )
    base.update(overrides)
    return CaseRecord(**base)


class TestComputeRowHash:
    def test_matches_the_documented_pipe_joined_convention(self):
        case = make_case()
        expected = hashlib.sha256(
            "|".join(getattr(case, f) for f in HASHED_FIELDS).encode()
        ).hexdigest()
        assert case.compute_row_hash() == expected

    def test_is_deterministic(self):
        assert make_case().compute_row_hash() == make_case().compute_row_hash()

    @pytest.mark.parametrize("field_name", HASHED_FIELDS)
    def test_every_hashed_field_changes_the_digest(self, field_name):
        assert make_case().compute_row_hash() != make_case(**{field_name: "CHANGED"}).compute_row_hash()

    def test_unhashed_fields_do_not_change_the_digest(self):
        # first_seen_at/last_seen_at are bookkeeping, not docket content.
        assert make_case().compute_row_hash() == make_case(first_seen_at="1999-01-01").compute_row_hash()

    def test_field_boundaries_are_not_ambiguous(self):
        # Without the "|" separator these two would collide.
        a = make_case(case_number="AB", style="C")
        b = make_case(case_number="A", style="BC")
        assert a.compute_row_hash() != b.compute_row_hash()


class TestDetailHash:
    def test_hashes_the_events_payload(self):
        case = make_case(events_json='[{"i":1}]')
        assert case.compute_detail_hash() == hashlib.sha256(b'[{"i":1}]').hexdigest()

    def test_refresh_populates_both(self):
        case = make_case()
        assert case.row_hash == "" and case.detail_hash == ""
        case.refresh_hashes()
        assert case.row_hash == case.compute_row_hash()
        assert case.detail_hash == case.compute_detail_hash()


class TestSettings:
    def test_constructs_with_no_arguments(self):
        # Every intake/notify helper takes a Settings; a zero-arg default keeps
        # them cheap to test and is relied on across this suite.
        assert Settings().plaintiff_name == ""

    def test_case_template_variables_are_present(self):
        # Issue #3 landed: all eight CLAUDE.md template variables are fields.
        # Round-trip and threshold coverage: tests/test_settings_cataloging.py.
        names = {f.name for f in dataclasses.fields(Settings)}
        required = {
            "plaintiff_name", "defendant_name", "plaintiff_counsel", "plaintiff_firm",
            "defendant_counsel", "defendant_firm", "judge_name", "case_no",
        }
        assert required <= names
