"""Behaviour the contract tests cannot reach: bad class tables (production and
mock) and persistence across a rebuild."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracts import ClassListLoadError, SourceContext, StorageError
from src.features import ProductionDocClassRegistry, ProductionDocFiling
from src.testing.mocks import MockDocClassRegistry
from tests.catalog_helpers import FILLED, activate
from tests.conftest import CLASSES_CSV, _production_classes

HEADER = "class_id,relative_path,scope\n"


@pytest.fixture
def built(tmp_path: Path):
    harness, registry, filing = _production_classes(tmp_path)
    harness.auth.register("alice", "correct horse")
    return harness, registry, filing, harness.auth.login("alice", "correct horse")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("class_id,relative_path\nC1,a\n", "columns"),
        ("class_id,relative_path\n", "columns"),
        ("", "columns"),
        ("class_id,relative_path,scope,scope\nC1,a,s,t\n", "columns"),
        (HEADER + "C1,a\n", "line 2"),
        (HEADER + "C1,a,s,extra\n", "line 2"),
        (HEADER + "C1, ,s\n", "line 2"),
        (HEADER + "C1,a,s\nc1,b,s\n", "repeated class_id"),
        (HEADER + "C1,a,s\nC2,A,s\n", "repeated relative_path"),
        (HEADER + "C1,../a,s\n", "plain relative"),
        (HEADER + "C1,/a,s\n", "plain relative"),
        (HEADER + "C1,C:/a,s\n", "plain relative"),
        (HEADER + "C1,a\\b,s\n", "plain relative"),
        (HEADER + "C1,a./b,s\n", "plain relative"),
    ],
)
@pytest.mark.parametrize("build", [ProductionDocClassRegistry, MockDocClassRegistry])
def test_bad_table_loads_nothing(built, tmp_path: Path, text, expected, build):
    harness, _, _, session = built
    table = tmp_path / "classes.csv"
    table.write_text(text, encoding="utf-8")
    with pytest.raises(ClassListLoadError) as caught:
        build(harness.auth, table).classes(session)
    # The mock words column problems per line; only production's wording is asserted.
    if build is ProductionDocClassRegistry:
        assert any(expected in problem for problem in caught.value.problems), caught.value.problems


@pytest.mark.parametrize("build", [ProductionDocClassRegistry, MockDocClassRegistry])
def test_unreadable_table_raises_contract_errors(built, tmp_path: Path, build):
    harness, _, _, session = built
    with pytest.raises(StorageError):
        build(harness.auth, tmp_path / "absent.csv").classes(session)
    garbled = tmp_path / "garbled.csv"
    garbled.write_bytes(HEADER.encode() + b"C1,\xff,s\n")
    with pytest.raises(ClassListLoadError):
        build(harness.auth, garbled).classes(session)


def test_blank_destination_creates_nothing(built, tmp_path: Path, monkeypatch):
    from contracts import RootNotFoundError

    _, _, filing, session = built
    monkeypatch.chdir(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(RootNotFoundError):
        filing.create_tree(session, "  ")
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_history_survives_a_rebuild(built, tmp_path: Path):
    harness, _, filing, session = built
    case = harness.cases.create_case(session, "20-CVD-6144-590")
    harness.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    (root / "match.txt").write_text("alpha beta\n", encoding="utf-8")
    harness.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    activate(harness, session, case.id)
    run = harness.classifier.start(session, case.id)
    harness.classifier.step(session, run.run_id)
    proposal = harness.review.proposals(session, case.id)[0]
    doc = harness.review.promote(session, case.id, proposal.proposal_id, "alice")
    entry = filing.assign(session, case.id, doc.doc_id, "C050301", "alice", "statement")

    registry = ProductionDocClassRegistry(harness.auth, CLASSES_CSV)
    rebuilt = ProductionDocFiling(tmp_path / "cases.db", harness.auth, harness.cases, registry)

    assert rebuilt.history(session, case.id) == [entry]
    assert rebuilt.assignments(session, case.id) == [entry]
