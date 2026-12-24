"""Contract tests for ``DocClassRegistry`` and ``DocFiling``."""

from __future__ import annotations

import csv
import dataclasses
from datetime import timedelta
from pathlib import Path

import pytest

from contracts import (
    AppError,
    CaseNotFoundError,
    ClassListLoadError,
    DocClass,
    DocClassError,
    FolderTreeError,
    InvalidAssignmentError,
    RootNotFoundError,
    SessionExpiredError,
    SourceContext,
    StorageError,
    UnknownClassError,
    UnknownDocError,
)
from tests.catalog_helpers import FILLED, activate

CLASSES_CSV = Path(__file__).resolve().parent.parent / "data" / "classes.csv"


def table() -> list[DocClass]:
    with CLASSES_CSV.open(encoding="utf-8-sig", newline="") as handle:
        return sorted((DocClass(**row) for row in csv.DictReader(handle)), key=lambda c: c.class_id)


@pytest.fixture
def signed_in(classes_services):
    harness, registry, filing = classes_services
    harness.auth.register("alice", "correct horse")
    session = harness.auth.login("alice", "correct horse")
    return harness, registry, filing, session


@pytest.fixture
def promoted(signed_in, tmp_path: Path):
    """A case holding one inventory document."""
    harness, registry, filing, session = signed_in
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
    return harness, filing, session, case, doc


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_exceptions_are_app_errors():
    for exc in (DocClassError, ClassListLoadError, UnknownClassError, InvalidAssignmentError, FolderTreeError):
        assert issubclass(exc, AppError)


def test_shipped_table_holds_79_distinct_classes():
    rows = table()
    assert len(rows) == 79
    assert len({r.class_id.lower() for r in rows}) == 79
    assert len({r.relative_path.lower() for r in rows}) == 79
    for row in rows:
        assert row.class_id and row.scope
        assert all(part not in ("", ".", "..") for part in row.relative_path.split("/")), row
        assert "\\" not in row.relative_path and ":" not in row.relative_path


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #


def test_registry_returns_the_table_sorted(signed_in):
    _, registry, _, session = signed_in
    assert registry.classes(session) == table()
    assert registry.get(session, "C050301").relative_path == "05_EVIDENCE/03_BANKING/Accounts"
    with pytest.raises(UnknownClassError):
        registry.get(session, "C999999")


# --------------------------------------------------------------------------- #
# Folder tree
# --------------------------------------------------------------------------- #


def test_create_tree_makes_every_folder_once(signed_in, tmp_path: Path):
    _, _, filing, session = signed_in
    dest = tmp_path / "staging"
    dest.mkdir()
    paths = sorted(c.relative_path for c in table())

    first = filing.create_tree(session, str(dest))
    assert sorted(first.created) == paths and first.existing == ()
    assert all((dest / p).is_dir() for p in paths)
    assert [p for p in dest.rglob("*") if not p.is_dir()] == []

    keep = dest / paths[0] / "keep.txt"
    keep.write_text("mine", encoding="utf-8")
    second = filing.create_tree(session, str(dest))
    assert second.created == () and sorted(second.existing) == paths
    assert keep.read_text(encoding="utf-8") == "mine"


def test_create_tree_needs_an_existing_folder(signed_in, tmp_path: Path):
    _, _, filing, session = signed_in
    with pytest.raises(RootNotFoundError):
        filing.create_tree(session, str(tmp_path / "absent"))
    assert not (tmp_path / "absent").exists()


def test_create_tree_stops_before_creating_when_blocked(signed_in, tmp_path: Path):
    _, _, filing, session = signed_in
    dest = tmp_path / "staging"
    dest.mkdir()
    (dest / "99_ARCHIVE").write_text("a file, not a folder", encoding="utf-8")
    with pytest.raises(FolderTreeError) as caught:
        filing.create_tree(session, str(dest))
    assert caught.value.blocked
    assert [p.name for p in dest.iterdir()] == ["99_ARCHIVE"]


def _dangling_link(link: Path, target: Path) -> None:
    """A link to a folder that no longer exists: a symlink, or on Windows
    without the symlink privilege, a junction."""
    target.mkdir()
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        winapi = pytest.importorskip("_winapi")
        winapi.CreateJunction(str(target), str(link))
    target.rmdir()


def test_create_tree_counts_a_dangling_link_as_blocking(signed_in, tmp_path: Path):
    _, _, filing, session = signed_in
    dest = tmp_path / "staging"
    dest.mkdir()
    _dangling_link(dest / "99_ARCHIVE", tmp_path / "gone")
    with pytest.raises(FolderTreeError) as caught:
        filing.create_tree(session, str(dest))
    assert caught.value.blocked == ("99_ARCHIVE",)
    assert [p.name for p in dest.iterdir()] == ["99_ARCHIVE"]


def test_create_tree_reports_a_filesystem_failure(signed_in, tmp_path: Path, monkeypatch):
    _, _, filing, session = signed_in
    dest = tmp_path / "staging"
    dest.mkdir()

    def denied(*_args, **_kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "mkdir", denied)
    with pytest.raises(StorageError):
        filing.create_tree(session, str(dest))


# --------------------------------------------------------------------------- #
# Assignment
# --------------------------------------------------------------------------- #


def test_assign_and_reassign_keep_history(promoted):
    harness, filing, session, case, doc = promoted
    assert filing.assignments(session, case.id) == []
    inventory = harness.review.inventory(session, case.id)

    first = filing.assign(session, case.id, doc.doc_id, "C050301", " alice ", " bank statement ")
    assert (first.class_id, first.previous_class_id) == ("C050301", "")
    assert (first.reviewer, first.reason) == ("alice", "bank statement")
    assert first.assigned_at.utcoffset() == timedelta(0)

    second = filing.assign(session, case.id, doc.doc_id, "C050601", "bob", "it is a card statement")
    assert second.previous_class_id == "C050301"
    assert filing.assignments(session, case.id) == [second]
    assert filing.history(session, case.id) == [first, second]
    assert filing.history(session, case.id, doc.doc_id) == [first, second]
    assert filing.history(session, case.id, "D999999") == []
    assert harness.review.inventory(session, case.id) == inventory


@pytest.mark.parametrize(
    "class_id, reviewer, reason, error",
    [
        ("C050301", "  ", "why", InvalidAssignmentError),
        ("C050301", "alice", "  ", InvalidAssignmentError),
        ("C999999", "alice", "why", UnknownClassError),
    ],
)
def test_assign_rejects_bad_input(promoted, class_id, reviewer, reason, error):
    _, filing, session, case, doc = promoted
    with pytest.raises(error):
        filing.assign(session, case.id, doc.doc_id, class_id, reviewer, reason)
    assert filing.history(session, case.id) == []


def test_assign_rejects_the_current_class_and_unknown_ids(promoted):
    _, filing, session, case, doc = promoted
    first = filing.assign(session, case.id, doc.doc_id, "C050301", "alice", "statement")
    with pytest.raises(InvalidAssignmentError):
        filing.assign(session, case.id, doc.doc_id, "C050301", "alice", "again")
    with pytest.raises(UnknownDocError):
        filing.assign(session, case.id, "D999999", "C050301", "alice", "statement")
    with pytest.raises(CaseNotFoundError):
        filing.assign(session, case.id + 1000, doc.doc_id, "C050301", "alice", "statement")
    assert filing.history(session, case.id) == [first]


def test_every_method_checks_the_session_first(signed_in):
    _, registry, filing, session = signed_in
    bogus = dataclasses.replace(session, token="nope")
    calls = (
        lambda: registry.classes(bogus),
        lambda: registry.get(bogus, "nope"),
        lambda: filing.create_tree(bogus, "nope"),
        lambda: filing.assign(bogus, 0, "nope", "nope", "", ""),
        lambda: filing.assignments(bogus, 0),
        lambda: filing.history(bogus, 0),
    )
    for call in calls:
        with pytest.raises(SessionExpiredError):
            call()
