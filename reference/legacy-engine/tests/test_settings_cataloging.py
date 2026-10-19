"""Cataloging-program Settings: eight template variables + thresholds (issue #3)."""
from __future__ import annotations

from app import db
from app.models import Settings, TEMPLATE_VARIABLES


def test_eight_template_variables_round_trip(temp_db):
    s = db.load_settings()
    s.plaintiff_name = "Hensley"
    s.defendant_name = "Cione"
    s.plaintiff_counsel = "(self / pro se)"
    s.plaintiff_firm = "(n/a)"
    s.defendant_counsel = "Wesley Steven White"
    s.defendant_firm = "(sole practitioner)"
    s.judge_name = "Jena Culler"
    s.case_no = "20-CVD-6144"
    db.save_settings(s)

    loaded = db.load_settings()
    assert len(TEMPLATE_VARIABLES) == 8
    assert loaded.template_variables() == {
        "plaintiff_name": "Hensley",
        "defendant_name": "Cione",
        "plaintiff_counsel": "(self / pro se)",
        "plaintiff_firm": "(n/a)",
        "defendant_counsel": "Wesley Steven White",
        "defendant_firm": "(sole practitioner)",
        "judge_name": "Jena Culler",
        "case_no": "20-CVD-6144",
    }
    assert loaded.missing_template_variables() == []


def test_empty_template_variables_are_reported(temp_db):
    s = Settings(plaintiff_name="Hensley")
    assert set(s.missing_template_variables()) == set(TEMPLATE_VARIABLES) - {"plaintiff_name"}


def test_thresholds_default_and_round_trip(temp_db):
    s = db.load_settings()
    assert s.confidence_threshold == 0.85
    assert s.ocr_empty_text_threshold == 50
    assert s.ocr_low_text_threshold == 500
    assert s.first_pages_ocr_window == 5

    s.confidence_threshold = 0.9
    s.first_pages_ocr_window = 3
    db.save_settings(s)
    loaded = db.load_settings()
    assert loaded.confidence_threshold == 0.9
    assert isinstance(loaded.confidence_threshold, float)
    assert loaded.first_pages_ocr_window == 3
