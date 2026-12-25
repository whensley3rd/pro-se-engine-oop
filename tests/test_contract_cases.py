"""Contract tests for ``CaseRegistry``. Run against every implementation."""

from __future__ import annotations

import dataclasses

import pytest

from contracts import (
    TEMPLATE_VARIABLES,
    AppError,
    Case,
    CaseAlreadyExistsError,
    CaseError,
    CaseNotFoundError,
    CaseSettings,
    InvalidCaseNumberError,
    InvalidSettingsError,
    Session,
    SessionExpiredError,
)


@pytest.fixture
def logged_in(case_services):
    auth, cases = case_services
    auth.register("alice", "correct horse")
    return auth, cases, auth.login("alice", "correct horse")


# --------------------------------------------------------------------------- #
# Implementation-free: the contract's own invariants
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (CaseError, InvalidCaseNumberError, CaseNotFoundError, CaseAlreadyExistsError, InvalidSettingsError):
        assert issubclass(exc, AppError)


def test_template_variables_are_the_eight_from_the_spec():
    assert TEMPLATE_VARIABLES == (
        "plaintiff_name",
        "defendant_name",
        "plaintiff_counsel",
        "plaintiff_firm",
        "defendant_counsel",
        "defendant_firm",
        "judge_name",
        "case_no",
    )
    assert set(TEMPLATE_VARIABLES) <= {f.name for f in dataclasses.fields(CaseSettings)}


def test_settings_defaults_match_spec():
    s = CaseSettings()
    assert s.confidence_threshold == 0.85
    assert (s.ocr_empty_text_threshold, s.ocr_low_text_threshold, s.ocr_low_text_per_page_threshold) == (50, 500, 100)
    assert s.first_pages_ocr_window == 5
    assert s.missing_template_variables() == TEMPLATE_VARIABLES


def test_dataclasses_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        CaseSettings().case_no = "x"  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# canonical_case_number
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "text,canonical",
    [
        ("20CVD006144-590", "20CVD006144-590"),
        ("20-CVD-6144", "20CVD006144"),
        ("20-CVD-006144-590", "20CVD006144-590"),
        ("20 cvd 006144 590", "20CVD006144-590"),
        ("  21cr12 ", "21CR000012"),
    ],
)
def test_canonical_case_number(case_services, text, canonical):
    _, cases = case_services
    assert cases.canonical_case_number(text) == canonical


@pytest.mark.parametrize("text", ["", "   ", "hello", "2020-CVD-6144", "CVD-6144", "20-CVD"])
def test_invalid_case_number_rejected(case_services, text):
    _, cases = case_services
    with pytest.raises(InvalidCaseNumberError):
        cases.canonical_case_number(text)


# --------------------------------------------------------------------------- #
# create / list / get
# --------------------------------------------------------------------------- #


def test_create_case_stores_canonical_form(logged_in):
    _, cases, session = logged_in
    case = cases.create_case(session, "20-CVD-6144-590")
    assert isinstance(case, Case)
    assert case.case_number == "20CVD006144-590"
    assert isinstance(case.id, int)
    assert case.created_at.tzinfo is not None, "created_at must be timezone-aware"


def test_cases_listed_in_creation_order_with_increasing_ids(logged_in):
    _, cases, session = logged_in
    a = cases.create_case(session, "20-CVD-1")
    b = cases.create_case(session, "21-CVD-2")
    assert b.id > a.id
    assert [c.id for c in cases.cases(session)] == [a.id, b.id]
    assert cases.get_case(session, b.id) == b


def test_duplicate_case_rejected_across_renderings(logged_in):
    _, cases, session = logged_in
    cases.create_case(session, "20CVD006144-590")
    with pytest.raises(CaseAlreadyExistsError):
        cases.create_case(session, "20-CVD-6144-590")


def test_invalid_case_number_on_create(logged_in):
    _, cases, session = logged_in
    with pytest.raises(InvalidCaseNumberError):
        cases.create_case(session, "not a case")
    assert cases.cases(session) == []


def test_unknown_case_id_rejected(logged_in):
    _, cases, session = logged_in
    with pytest.raises(CaseNotFoundError):
        cases.get_case(session, 999)
    with pytest.raises(CaseNotFoundError):
        cases.settings(session, 999)
    with pytest.raises(CaseNotFoundError):
        cases.update_settings(session, 999, CaseSettings())


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #


def test_new_case_settings_default_case_no_only(logged_in):
    _, cases, session = logged_in
    case = cases.create_case(session, "20-CVD-6144-590")
    s = cases.settings(session, case.id)
    assert s.case_no == "20CVD006144-590"
    assert s.missing_template_variables() == tuple(n for n in TEMPLATE_VARIABLES if n != "case_no")
    assert s.confidence_threshold == 0.85


def test_update_settings_round_trips_and_strips(logged_in):
    _, cases, session = logged_in
    case = cases.create_case(session, "20-CVD-6144-590")
    wanted = CaseSettings(
        plaintiff_name="  Winston Hensley ",
        defendant_name="Erika Cione",
        plaintiff_counsel="self",
        plaintiff_firm="n/a",
        defendant_counsel="Wesley Steven White",
        defendant_firm="sole practitioner",
        judge_name="Jena Culler",
        case_no="20CVD006144-590",
        confidence_threshold=0.9,
        working_ledger_path="C:/ledger.xlsx",
        workspace_path="C:/cases/20CVD006144-590",
    )
    stored = cases.update_settings(session, case.id, wanted)
    assert stored.plaintiff_name == "Winston Hensley"
    assert stored == dataclasses.replace(wanted, plaintiff_name="Winston Hensley")
    assert cases.settings(session, case.id) == stored
    assert stored.missing_template_variables() == ()


@pytest.mark.parametrize(
    "bad",
    [
        {"confidence_threshold": 1.5},
        {"confidence_threshold": -0.1},
        {"ocr_empty_text_threshold": -1},
        {"ocr_low_text_threshold": -1},
        {"ocr_low_text_per_page_threshold": -1},
        {"first_pages_ocr_window": 0},
    ],
)
def test_invalid_settings_rejected_and_not_stored(logged_in, bad):
    _, cases, session = logged_in
    case = cases.create_case(session, "20-CVD-6144-590")
    before = cases.settings(session, case.id)
    with pytest.raises(InvalidSettingsError):
        cases.update_settings(session, case.id, CaseSettings(**bad))
    assert cases.settings(session, case.id) == before


# --------------------------------------------------------------------------- #
# sessions
# --------------------------------------------------------------------------- #


def test_logged_out_session_rejected(logged_in):
    auth, cases, session = logged_in
    case = cases.create_case(session, "20-CVD-6144-590")
    auth.logout(session)
    for call in (
        lambda: cases.create_case(session, "21-CVD-1"),
        lambda: cases.cases(session),
        lambda: cases.get_case(session, case.id),
        lambda: cases.settings(session, case.id),
        lambda: cases.update_settings(session, case.id, CaseSettings()),
    ):
        with pytest.raises(SessionExpiredError):
            call()


def test_unknown_session_rejected(case_services):
    auth, cases = case_services
    user = auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    forged = Session(token="not-a-real-token", user=user, expires_at=session.expires_at)
    with pytest.raises(SessionExpiredError):
        cases.cases(forged)


def test_canonical_case_number_needs_no_session(case_services):
    _, cases = case_services
    assert cases.canonical_case_number("20-CVD-6144") == "20CVD006144"


@pytest.mark.parametrize(("first", "second"), [("20CVD6144", "20CVD6144-590"), ("20CVD6144-590", "20CVD6144")])
def test_a_county_code_does_not_make_a_second_case(logged_in, first, second):
    _auth, cases, session = logged_in
    stored = cases.create_case(session, first).case_number
    with pytest.raises(CaseAlreadyExistsError) as caught:
        cases.create_case(session, second)
    assert caught.value.args == (stored,)


def test_two_counties_are_two_cases(logged_in):
    _auth, cases, session = logged_in
    cases.create_case(session, "20CVD6144-590")
    cases.create_case(session, "20CVD6144-910")
    with pytest.raises(CaseAlreadyExistsError):
        cases.create_case(session, "20CVD6144")
