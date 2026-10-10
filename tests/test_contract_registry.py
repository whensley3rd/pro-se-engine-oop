"""Contract tests for ``DocTypeRegistry`` and ``Vocabulary``."""

from __future__ import annotations

import dataclasses

import pytest

from contracts import (
    VOCABULARY_FIELDS,
    AppError,
    DocType,
    RegistryError,
    RegistryLoadError,
    SessionExpiredError,
    UnknownDocTypeError,
    VocabularyEntry,
    VocabularyError,
)


@pytest.fixture
def logged_in(catalog):
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    return catalog, session, case


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (RegistryError, RegistryLoadError, UnknownDocTypeError):
        assert issubclass(exc, AppError)
    assert RegistryLoadError(("a: bad", "b: worse")).problems == ("a: bad", "b: worse")


def test_vocabulary_fields_are_the_eleven_dimensions():
    assert set(VOCABULARY_FIELDS) == {
        "doc_type", "document_family", "party", "custodian", "source_context", "issue_tag",
        "privilege_class", "event_date_basis", "anchor_class", "match_mode", "medium",
    }


def test_doc_type_is_frozen_with_tuple_fields():
    names = {f.name for f in dataclasses.fields(DocType)}
    assert {"name", "family", "fields", "minimum_anchor_classes", "default_privilege_class", "high_risk"} <= names
    with pytest.raises(dataclasses.FrozenInstanceError):
        VocabularyEntry("doc_type", "x", "", None).value = "y"  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# DocTypeRegistry
# --------------------------------------------------------------------------- #


def test_registry_loads_sorted_and_consistent_with_vocabulary(logged_in):
    catalog, session, case = logged_in
    types = catalog.registry.doc_types(session)
    assert types and [t.name for t in types] == sorted(t.name for t in types)
    assert any(t.high_risk for t in types)
    for t in types:
        assert catalog.vocabulary.is_allowed(session, case.id, "doc_type", t.name)
        assert catalog.vocabulary.is_allowed(session, case.id, "document_family", t.family)
        for ac in t.minimum_anchor_classes:
            assert catalog.vocabulary.is_allowed(session, case.id, "anchor_class", ac)
    assert catalog.registry.get(session, catalog.doc_type.name) == catalog.doc_type


def test_harness_doc_type_is_usable_for_rule_tests(logged_in):
    catalog, _, _ = logged_in
    assert catalog.doc_type.minimum_anchor_classes
    assert not any(f.required for f in catalog.doc_type.fields)


def test_unknown_doc_type_rejected(logged_in):
    catalog, session, _ = logged_in
    with pytest.raises(UnknownDocTypeError):
        catalog.registry.get(session, "no_such_type")


# --------------------------------------------------------------------------- #
# Vocabulary
# --------------------------------------------------------------------------- #


def test_entries_cover_every_dimension(logged_in):
    catalog, session, case = logged_in
    for field in VOCABULARY_FIELDS:
        rows = catalog.vocabulary.entries(session, case.id, field)
        assert rows, field
        assert all(r.field_name == field for r in rows)
    assert len(catalog.vocabulary.entries(session, case.id)) == sum(
        len(catalog.vocabulary.entries(session, case.id, f)) for f in VOCABULARY_FIELDS
    )


def test_unknown_field_rejected(logged_in):
    catalog, session, case = logged_in
    with pytest.raises(VocabularyError):
        catalog.vocabulary.entries(session, case.id, "colour")
    with pytest.raises(VocabularyError):
        catalog.vocabulary.is_allowed(session, case.id, "colour", "red")
    with pytest.raises(VocabularyError):
        catalog.vocabulary.add_value(session, case.id, "colour", "red", "a colour", "alice")


def test_unknown_value_is_not_allowed_and_never_coerced(logged_in):
    catalog, session, case = logged_in
    assert not catalog.vocabulary.is_allowed(session, case.id, "issue_tag", "made_up_tag")
    assert not catalog.vocabulary.is_allowed(session, case.id, "issue_tag", "")


def test_add_then_deprecate_value(logged_in):
    catalog, session, case = logged_in
    added = catalog.vocabulary.add_value(session, case.id, "issue_tag", "new_tag", "A new tag.", "alice")
    assert isinstance(added, VocabularyEntry)
    assert (added.field_name, added.value, added.deprecated) == ("issue_tag", "new_tag", False)
    assert added.added_date is not None
    assert catalog.vocabulary.is_allowed(session, case.id, "issue_tag", "new_tag")

    with pytest.raises(VocabularyError):
        catalog.vocabulary.add_value(session, case.id, "issue_tag", "new_tag", "dup", "alice")
    with pytest.raises(VocabularyError):
        catalog.vocabulary.add_value(session, case.id, "issue_tag", "  ", "blank", "alice")

    gone = catalog.vocabulary.deprecate(session, case.id, "issue_tag", "new_tag", "mistake", "alice")
    assert gone.deprecated and gone.deprecated_reason == "mistake" and gone.deprecated_date is not None
    assert not catalog.vocabulary.is_allowed(session, case.id, "issue_tag", "new_tag")
    assert gone in catalog.vocabulary.entries(session, case.id, "issue_tag"), "deprecated rows stay readable"
    with pytest.raises(VocabularyError):
        catalog.vocabulary.deprecate(session, case.id, "issue_tag", "new_tag", "again", "alice")
    with pytest.raises(VocabularyError):
        catalog.vocabulary.add_value(session, case.id, "issue_tag", "new_tag", "revive", "alice")


def test_logged_out_session_rejected(logged_in):
    catalog, session, case = logged_in
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        catalog.registry.doc_types(session)
    with pytest.raises(SessionExpiredError):
        catalog.vocabulary.entries(session, case.id)
