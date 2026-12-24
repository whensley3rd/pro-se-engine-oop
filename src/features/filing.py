"""SQLite and filesystem implementation of ``contracts.DocFiling``.

The class history is append-only (``doc_class_history``); a document's
current class is its newest row. The inventory is only read here. The folder
tree is empty folders: nothing is moved, copied or deleted.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from contracts import (
    CaseRegistry,
    ClassAssignment,
    DocClassRegistry,
    DocFiling,
    FolderTreeError,
    FolderTreeReport,
    InvalidAssignmentError,
    RootNotFoundError,
    Session,
    StorageError,
    UnknownDocError,
    UserAuthenticator,
)
from src.features.catalog_engine import CATALOG_SCHEMA, parse_id

_SCHEMA = """
CREATE TABLE IF NOT EXISTS doc_class_history (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id           INTEGER NOT NULL,
    doc_id            TEXT    NOT NULL,
    class_id          TEXT    NOT NULL,
    previous_class_id TEXT    NOT NULL,
    reviewer          TEXT    NOT NULL,
    reason            TEXT    NOT NULL,
    assigned_at       TEXT    NOT NULL
);
"""
_COLUMNS = "doc_id, class_id, previous_class_id, reviewer, reason, assigned_at"


class ProductionDocFiling(DocFiling):
    """Folder tree creation and per-document class assignment.

    Args:
        db_path: Database file shared with the other production features.
        authenticator: Validates the session for calls that name no case.
        cases: Resolves the case before any read or write.
        registry: The class table.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        registry: DocClassRegistry,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._registry = registry
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.executescript(CATALOG_SCHEMA + _SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def create_tree(self, session: Session, dest_folder: str) -> FolderTreeReport:
        self._auth.current_user(session)
        paths = [c.relative_path for c in self._registry.classes(session)]
        root = Path(dest_folder)
        # Path("") is the working directory, which nobody chose.
        if not dest_folder.strip() or not root.is_dir():
            raise RootNotFoundError(dest_folder)
        try:
            blocked = _blocked(root, paths)
            if blocked:
                raise FolderTreeError(blocked)
            created: list[str] = []
            existing: list[str] = []
            for relative in paths:
                folder = root / relative
                (existing if folder.is_dir() else created).append(relative)
                folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        return FolderTreeReport(dest_folder, tuple(created), tuple(existing))

    def assign(
        self, session: Session, case_id: int, doc_id: str, class_id: str, reviewer: str, reason: str
    ) -> ClassAssignment:
        self._cases.get_case(session, case_id)
        reviewer, reason = reviewer.strip(), reason.strip()
        if not reviewer or not reason:
            raise InvalidAssignmentError(doc_id)
        self._require_doc(case_id, doc_id)
        self._registry.get(session, class_id)
        stamp = datetime.now(timezone.utc)
        try:
            with self._db:
                # Take the write lock before reading, so the previous class cannot change underneath.
                self._db.execute("BEGIN IMMEDIATE")
                latest = self._db.execute(
                    "SELECT class_id FROM doc_class_history WHERE case_id = ? AND doc_id = ? ORDER BY id DESC LIMIT 1",
                    (case_id, doc_id),
                ).fetchone()
                previous = latest[0] if latest else ""
                if previous == class_id:
                    raise InvalidAssignmentError(doc_id)
                self._db.execute(
                    f"INSERT INTO doc_class_history (case_id, {_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (case_id, doc_id, class_id, previous, reviewer, reason, stamp.isoformat()),
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        return ClassAssignment(doc_id, class_id, previous, reviewer, reason, stamp)

    def assignments(self, session: Session, case_id: int) -> list[ClassAssignment]:
        current = {entry.doc_id: entry for entry in self.history(session, case_id)}
        # Document ids are zero-padded to six digits; longer ones sort after them.
        return [current[doc_id] for doc_id in sorted(current, key=lambda d: (len(d), d))]

    def history(self, session: Session, case_id: int, doc_id: str | None = None) -> list[ClassAssignment]:
        self._cases.get_case(session, case_id)
        sql = f"SELECT {_COLUMNS} FROM doc_class_history WHERE case_id = ?"
        params: list = [case_id]
        if doc_id is not None:
            sql += " AND doc_id = ?"
            params.append(doc_id)
        try:
            rows = self._db.execute(sql + " ORDER BY id", params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        return [ClassAssignment(*row[:5], datetime.fromisoformat(row[5])) for row in rows]

    # ------------------------------------------------------------------ #
    # Private
    # ------------------------------------------------------------------ #

    def _require_doc(self, case_id: int, doc_id: str) -> None:
        row_id = parse_id(doc_id, "D")
        # Only the canonical spelling names a document, so history never splits across "D1" and "D000001".
        if row_id is None or doc_id != f"D{row_id:06d}":
            raise UnknownDocError(doc_id)
        try:
            found = self._db.execute(
                "SELECT 1 FROM catalog_inventory WHERE id = ? AND case_id = ?", (row_id, case_id)
            ).fetchone()
        except (sqlite3.Error, OverflowError) as exc:
            raise StorageError(str(exc)) from exc
        if found is None:
            raise UnknownDocError(doc_id)


def _blocked(root: Path, paths: list[str]) -> tuple[str, ...]:
    """Relative paths the tree needs that are occupied by a non-folder."""
    blocked: set[str] = set()
    for relative in paths:
        folder = root
        for part in relative.split("/"):
            folder = folder / part
            # lexists: a dangling link is in the way although exists() says it is not there.
            if os.path.lexists(folder) and not folder.is_dir():
                blocked.add(folder.relative_to(root).as_posix())
    return tuple(sorted(blocked))
