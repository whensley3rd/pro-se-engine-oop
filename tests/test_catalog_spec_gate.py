"""Regression checks for the reference owner decisions tracked in issue #47."""

from dataclasses import fields
from pathlib import Path
import re
import sqlite3

import pytest
import yaml

from contracts import CaseSettings, DocRecord, EventDateBasis, Medium, Phase2Status, SourceContext
from src.features.catalog_engine import (
    CATALOG_SCHEMA,
    load_doc_types,
    read_vocabulary_csv,
    seed_values,
    validate_field_value,
)
from src.features.registry import load_registry
from tests.conftest import _production_intake


DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture
def vocabulary():
    return seed_values(read_vocabulary_csv(DATA / "vocabulary.csv"))


@pytest.fixture
def registry():
    return {
        name: entry.doc_type
        for name, entry in load_registry(DATA / "doc_types", DATA / "vocabulary.csv").items()
    }


def test_seed_preserves_reference_vocabulary_baseline(vocabulary):
    rows = read_vocabulary_csv(DATA / "vocabulary.csv")
    assert len(rows) == 142
    assert len({(row["field_name"], row["value"]) for row in rows}) == 142
    assert len(vocabulary["issue_tag"]) == 15
    assert len(vocabulary["custodian"]) == 10
    assert "text_doc" in vocabulary["medium"]
    assert "text_export" not in vocabulary["medium"]
    assert {"scheduled_for", "proceeding_date"} <= vocabulary["event_date_basis"]
    assert {EventDateBasis.SCHEDULED_FOR.value, EventDateBasis.PROCEEDING_DATE.value} <= vocabulary["event_date_basis"]
    assert all(re.fullmatch(r"[a-z]+(?:_[a-z]+)*", value) for value in vocabulary["party"])
    native_export = next(row for row in rows if (row["field_name"], row["value"]) == ("medium", "native_export"))
    assert ".msg" in native_export["definition"]
    assert "direction" not in vocabulary
    assert not {"blank_form", "public_record", "discovery_production", "case_event", "w2", "w_2"} & vocabulary["doc_type"]


def test_motion_registry_preserves_owner_decisions(registry):
    assert set(registry) == {"bank_statement", "motion_filed", "motion_draft", "unknown_pending_review"}
    assert "filed_stamp_anchor" in registry["motion_filed"].minimum_anchor_classes
    assert "draft_marker" in registry["motion_draft"].minimum_anchor_classes
    draft_fields = {field.name: field for field in registry["motion_draft"].fields}
    filed_fields = {field.name: field for field in registry["motion_filed"].fields}
    assert not draft_fields["author"].required
    assert draft_fields["motion_type"].enum_values == filed_fields["motion_type"].enum_values
    assert draft_fields["motion_type"].enum_values
    draft = yaml.safe_load((DATA / "doc_types" / "motion_draft.yaml").read_text(encoding="utf-8"))
    assert draft["fields"]["motion_type"]["enum_ref"] == "motion_filed.motion_type"


@pytest.mark.parametrize("value", ["plaintiff", "Plaintiff", "PLAINTIFF", " Plaintiff "])
def test_party_ref_is_case_insensitive(registry, vocabulary, value):
    filer = next(field for field in registry["motion_filed"].fields if field.name == "filer")
    allowed = lambda dimension, candidate: candidate in vocabulary.get(dimension, set())
    assert validate_field_value(filer, value, allowed) == (True, "plaintiff", "")
    assert not validate_field_value(filer, "not_a_party", allowed)[0]


def test_direction_is_a_per_type_registry_enum(tmp_path, vocabulary):
    for name, options in (
        ("correspondence_email", ["inbound", "outbound"]),
        ("correspondence_letter", ["received", "sent"]),
    ):
        entry = {
            "doc_type": name,
            "document_family": "correspondence",
            "fields": {"direction": {"kind": "enum", "enum_values": options, "required": False}},
        }
        (tmp_path / f"{name}.yaml").write_text(yaml.safe_dump(entry), encoding="utf-8")
    entries, problems = load_doc_types(tmp_path, vocabulary)
    assert not problems
    email_direction = entries["correspondence_email"].doc_type.fields[0]
    letter_direction = entries["correspondence_letter"].doc_type.fields[0]
    assert email_direction.enum_values == ("inbound", "outbound")
    assert letter_direction.enum_values == ("received", "sent")
    assert validate_field_value(email_direction, "inbound", lambda *_: False)[0]
    assert not validate_field_value(letter_direction, "inbound", lambda *_: False)[0]


def test_inventory_preserves_parent_doc_id():
    assert "parent_doc_id" in {field.name for field in fields(DocRecord)}
    with sqlite3.connect(":memory:") as db:
        db.executescript(CATALOG_SCHEMA)
        columns = {row[1] for row in db.execute("PRAGMA table_info(catalog_inventory)")}
    assert "parent_doc_id" in columns


def test_msg_routing_default_confidence_and_separate_batches(tmp_path):
    auth, cases, intake = _production_intake(tmp_path)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20-CVD-1234-590")
    assert CaseSettings().confidence_threshold == 0.85
    assert cases.settings(session, case.id).confidence_threshold == 0.85
    batches = []
    for name in ("first", "second"):
        root = tmp_path / name
        root.mkdir()
        (root / "message.MSG").write_bytes(b"synthetic native message")
        batch = intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
        batches.append(batch.batch_id)
        (record,) = intake.files(session, case.id, batch_id=batch.batch_id)
        assert record.medium is Medium.NATIVE_EXPORT
        assert record.phase2_status is Phase2Status.DEFERRED
    assert batches[0] != batches[1]
