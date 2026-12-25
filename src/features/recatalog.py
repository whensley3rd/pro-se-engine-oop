"""SQLite implementation of ``contracts.InventoryEditor``."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from contracts import (
    DOC_STATUSES,
    CaseRegistry,
    ColumnChange,
    DocChange,
    DocRecord,
    DocSelection,
    DocTypeRegistry,
    EmptyRecatalogError,
    InventoryEditor,
    LogAction,
    ProposalReview,
    RecatalogResult,
    Session,
    StorageError,
    UndoConflictError,
    UnknownDocTypeError,
    Vocabulary,
    VocabularyError,
)
from src.features.catalog_engine import CATALOG_SCHEMA, dump_json, format_id, insert_decision, now, parse_id

_ACTIONS = {
    "doc_type": LogAction.RECLASSIFY,
    "document_family": LogAction.RECLASSIFY,
    "custodian": LogAction.RECLASSIFY,
    "privilege_class": LogAction.PRIVILEGE_CHANGE,
    "issue_tags": LogAction.RELEVANCE_CHANGE,
    "status": LogAction.RELEVANCE_CHANGE,
}
_EVERY_ROW = 1_000_000


def _stored(doc: DocRecord, column: str) -> str:
    if column == "issue_tags":
        return dump_json(list(doc.issue_tags))
    if column == "privilege_class":
        return doc.privilege_class.value
    return getattr(doc, column)


class ProductionInventoryEditor(InventoryEditor):
    """Previews, applies and undoes changes to ``catalog_inventory``.

    Args:
        db_path: Database file shared with the other production features.
        cases: Validates the session and resolves the case.
        review: Reads the inventory and the decision log.
        registry: Supplies the family of a new doc-type.
        vocabulary: Every new category value is validated against it.
    """

    def __init__(
        self,
        db_path: str | Path,
        cases: CaseRegistry,
        review: ProposalReview,
        registry: DocTypeRegistry,
        vocabulary: Vocabulary,
    ) -> None:
        self._cases = cases
        self._review = review
        self._registry = registry
        self._vocabulary = vocabulary
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.executescript(CATALOG_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def recatalog(
        self,
        session: Session,
        case_id: int,
        selection: DocSelection,
        change: DocChange,
        reviewer: str,
        reason: str,
        commit: bool = False,
    ) -> RecatalogResult:
        self._cases.get_case(session, case_id)
        if not reason.strip() or selection == DocSelection() or change == DocChange():
            raise EmptyRecatalogError()
        wanted = self._wanted(session, case_id, change)
        changes = []
        for doc in self._review.inventory(session, case_id, limit=_EVERY_ROW):
            if (
                (selection.doc_ids and doc.doc_id not in selection.doc_ids)
                or (selection.doc_type and doc.doc_type != selection.doc_type)
                or (selection.custodian and doc.custodian != selection.custodian)
                or (selection.issue_tag and selection.issue_tag not in doc.issue_tags)
            ):
                continue
            for column, new in wanted.items():
                old = _stored(doc, column)
                if old != new:
                    changes.append(ColumnChange(doc.doc_id, column, old, new))
        return self._finish(session, case_id, tuple(changes), reviewer, reason.strip(), commit)

    def undo(
        self,
        session: Session,
        case_id: int,
        first_log_id: str,
        last_log_id: str,
        reviewer: str,
        reason: str,
        commit: bool = False,
    ) -> RecatalogResult:
        self._cases.get_case(session, case_id)
        if not reason.strip():
            raise EmptyRecatalogError()
        first, last = parse_id(first_log_id, "L"), parse_id(last_log_id, "L")
        if first is None or last is None:
            raise UndoConflictError(f"{first_log_id}..{last_log_id}")
        entries = [
            e for e in self._review.decision_log(session, case_id)
            if first <= parse_id(e.log_id, "L") <= last and e.subject_id.startswith("D") and "=" in e.from_value
        ]
        if not entries:
            raise UndoConflictError(f"{first_log_id}..{last_log_id}")
        docs = {d.doc_id: d for d in self._review.inventory(session, case_id, limit=_EVERY_ROW)}
        value: dict[tuple[str, str], str] = {}
        original: dict[tuple[str, str], str] = {}
        for entry in reversed(entries):
            column, _, old = entry.from_value.partition("=")
            new = entry.to_value.partition("=")[2]
            doc = docs.get(entry.subject_id)
            if doc is None or column not in _ACTIONS:
                raise UndoConflictError(entry.log_id)
            key = (entry.subject_id, column)
            original.setdefault(key, _stored(doc, column))
            if value.get(key, original[key]) != new:
                raise UndoConflictError(entry.log_id)
            value[key] = old
        changes = tuple(
            ColumnChange(doc_id, column, original[doc_id, column], old)
            for (doc_id, column), old in value.items()
            if original[doc_id, column] != old
        )
        return self._finish(session, case_id, changes, reviewer, reason.strip(), commit)

    def _wanted(self, session: Session, case_id: int, change: DocChange) -> dict[str, str]:
        def check(field: str, value: str) -> None:
            if not self._vocabulary.is_allowed(session, case_id, field, value):
                raise VocabularyError(value)

        wanted: dict[str, str] = {}
        if change.doc_type is not None:
            check("doc_type", change.doc_type)
            try:
                family = self._registry.get(session, change.doc_type).family
            except UnknownDocTypeError as exc:
                raise VocabularyError(change.doc_type) from exc
            wanted["doc_type"], wanted["document_family"] = change.doc_type, family
        if change.custodian is not None:
            if change.custodian:
                check("custodian", change.custodian)
            wanted["custodian"] = change.custodian
        if change.issue_tags is not None:
            for tag in change.issue_tags:
                check("issue_tag", tag)
            wanted["issue_tags"] = dump_json(list(change.issue_tags))
        if change.privilege_class is not None:
            check("privilege_class", change.privilege_class.value)
            wanted["privilege_class"] = change.privilege_class.value
        if change.status is not None:
            if change.status not in DOC_STATUSES:
                raise VocabularyError(change.status)
            wanted["status"] = change.status
        return wanted

    def _finish(self, session, case_id, changes, reviewer, reason, commit) -> RecatalogResult:
        if not commit or not changes:
            return RecatalogResult(changes, commit)
        before = len(self._review.decision_log(session, case_id))
        self._write(case_id, changes, reviewer, reason)
        written = self._review.decision_log(session, case_id)[before:]
        return RecatalogResult(changes, True, written[0].log_id, written[-1].log_id)

    def _write(self, case_id: int, changes: tuple[ColumnChange, ...], reviewer: str, reason: str) -> None:
        """One transaction for every row and its log entry."""
        stamp = now().isoformat()
        try:
            with self._db:
                for c in changes:
                    # column comes from _ACTIONS, never from the caller's text
                    self._db.execute(
                        f"UPDATE catalog_inventory SET {c.column} = ?, last_modified = ?, modified_by = ?"
                        " WHERE id = ? AND case_id = ?",
                        (c.new, stamp, reviewer, parse_id(c.doc_id, "D"), case_id),
                    )
                    insert_decision(
                        self._db, case_id, c.doc_id, _ACTIONS[c.column], f"{c.column}={c.old}",
                        f"{c.column}={c.new}", reason, reviewer, commit=False,
                    )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
