"""Contract tests for ``InventoryEditor``: preview, commit and undo."""

from __future__ import annotations

import pytest

from contracts import (
    DocChange,
    DocSelection,
    EmptyRecatalogError,
    LogAction,
    PrivilegeClass,
    SessionExpiredError,
    SourceContext,
    UndoConflictError,
    VocabularyError,
)
from tests.catalog_helpers import FILLED, activate


@pytest.fixture
def stocked(editor_services, tmp_path):
    catalog, editor = editor_services
    catalog.auth.register("alice", "correct horse")
    session = catalog.auth.login("alice", "correct horse")
    case = catalog.cases.create_case(session, "20-CVD-6144-590")
    catalog.cases.update_settings(session, case.id, FILLED)
    root = tmp_path / "originals"
    root.mkdir()
    (root / "match.txt").write_text("alpha beta\n", encoding="utf-8")
    catalog.intake.intake(session, case.id, str(root), SourceContext.LOCAL_DISK)
    activate(catalog, session, case.id)
    run = catalog.classifier.start(session, case.id)
    catalog.classifier.step(session, run.run_id)
    proposal = catalog.review.proposals(session, case.id)[0]
    doc = catalog.review.promote(session, case.id, proposal.proposal_id, "alice")
    return catalog, editor, session, case, doc


def _withdraw(editor, session, case, doc, **kwargs):
    return editor.recatalog(
        session, case.id, DocSelection(doc_ids=(doc.doc_id,)),
        DocChange(status="withdrawn", privilege_class=PrivilegeClass.OTHER), "alice", "duplicate", **kwargs,
    )


def test_preview_writes_nothing(stocked):
    catalog, editor, session, case, doc = stocked
    log = catalog.review.decision_log(session, case.id)
    result = _withdraw(editor, session, case, doc)
    assert not result.committed and {c.column for c in result.changes} == {"status", "privilege_class"}
    assert catalog.review.inventory(session, case.id) == [doc]
    assert catalog.review.decision_log(session, case.id) == log


def test_commit_logs_old_values_and_undo_puts_them_back(stocked):
    catalog, editor, session, case, doc = stocked
    result = _withdraw(editor, session, case, doc, commit=True)
    changed = catalog.review.inventory(session, case.id)[0]
    assert (changed.status, changed.privilege_class) == ("withdrawn", PrivilegeClass.OTHER)
    logged = catalog.review.decision_log(session, case.id, doc.doc_id)
    assert {e.action for e in logged} == {LogAction.PRIVILEGE_CHANGE, LogAction.RELEVANCE_CHANGE}
    assert "status=active" in {e.from_value for e in logged}
    undone = editor.undo(session, case.id, result.first_log_id, result.last_log_id, "alice", "mistake", commit=True)
    assert undone.committed
    restored = catalog.review.inventory(session, case.id)[0]
    assert (restored.status, restored.privilege_class) == (doc.status, doc.privilege_class)
    with pytest.raises(UndoConflictError):
        editor.undo(session, case.id, result.first_log_id, result.last_log_id, "alice", "again", commit=True)


def test_refusals(stocked):
    catalog, editor, session, case, doc = stocked
    one = DocSelection(doc_ids=(doc.doc_id,))
    for selection, change, reason in (
        (DocSelection(), DocChange(status="withdrawn"), "r"),
        (one, DocChange(), "r"),
        (one, DocChange(status="withdrawn"), " "),
    ):
        with pytest.raises(EmptyRecatalogError):
            editor.recatalog(session, case.id, selection, change, "alice", reason, commit=True)
    for change in (DocChange(status="deleted"), DocChange(custodian="nobody-listed")):
        with pytest.raises(VocabularyError):
            editor.recatalog(session, case.id, one, change, "alice", "r", commit=True)
    with pytest.raises(UndoConflictError):
        editor.undo(session, case.id, "L999998", "L999999", "alice", "r")
    catalog.auth.logout(session)
    with pytest.raises(SessionExpiredError):
        editor.undo(session, case.id, "L000001", "L000002", "alice", "r")
