"""SQLite-backed implementation of ``contracts.Vocabulary`` (layer 1).

Each case gets its own copy of the sheet, seeded from the vocabulary CSV
(ported from ``docs/spec_gate/03_vocabulary_draft.csv``, shipped as
``data/vocabulary.csv``) the first time the case's vocabulary is touched.
Deprecated seed rows are copied too: they stay readable and stay rejected.
Nothing is ever deleted; ``add_value`` and ``deprecate`` are the only
writes, and each records who did it and when (``added_by`` /
``deprecated_by`` columns), which is the log the contract asks for.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from contracts import (
    VOCABULARY_FIELDS,
    CaseRegistry,
    Session,
    StorageError,
    UserAuthenticator,
    Vocabulary,
    VocabularyEntry,
    VocabularyError,
)
from src.features.catalog_engine import CATALOG_SCHEMA, read_vocabulary_csv

_COLUMNS = (
    "field_name, value, definition, added_date, deprecated, deprecated_date, deprecated_reason"
)


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _date_from_db(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


class ProductionVocabulary(Vocabulary):
    """The per-case controlled vocabulary on top of SQLite.

    Args:
        db_path: Database file shared with the other production features.
        authenticator: Kept for parity; sessions are validated through ``cases``.
        cases: Resolves the case (``CaseNotFoundError``) before any read.
        seed_csv: The sheet a new case's vocabulary is copied from.
    """

    def __init__(
        self, db_path: str | Path, authenticator: UserAuthenticator, cases: CaseRegistry, seed_csv: str | Path
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._seed_csv = Path(seed_csv)
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.executescript(CATALOG_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def entries(self, session: Session, case_id: int, field_name: str | None = None) -> list[VocabularyEntry]:
        self._sheet(session, case_id)
        if field_name is None:
            rows = self._query(
                f"SELECT {_COLUMNS} FROM catalog_vocabulary WHERE case_id = ? ORDER BY id", (case_id,)
            )
            by_field = {f: i for i, f in enumerate(VOCABULARY_FIELDS)}
            rows.sort(key=lambda r: by_field.get(r[0], len(by_field)))
            return [self._entry(r) for r in rows]
        self._check_field(field_name)
        rows = self._query(
            f"SELECT {_COLUMNS} FROM catalog_vocabulary WHERE case_id = ? AND field_name = ? ORDER BY id",
            (case_id, field_name),
        )
        return [self._entry(r) for r in rows]

    def is_allowed(self, session: Session, case_id: int, field_name: str, value: str) -> bool:
        self._sheet(session, case_id)
        self._check_field(field_name)
        rows = self._query(
            "SELECT deprecated FROM catalog_vocabulary WHERE case_id = ? AND field_name = ? AND value = ?",
            (case_id, field_name, value),
        )
        return bool(rows) and not rows[0][0]

    def add_value(
        self, session: Session, case_id: int, field_name: str, value: str, definition: str, actor: str
    ) -> VocabularyEntry:
        self._sheet(session, case_id)
        self._check_field(field_name)
        value = value.strip()
        if not value:
            raise VocabularyError(value)
        if self._query(
            "SELECT 1 FROM catalog_vocabulary WHERE case_id = ? AND field_name = ? AND value = ?",
            (case_id, field_name, value),
        ):
            raise VocabularyError(value)
        self._write(
            "INSERT INTO catalog_vocabulary (case_id, field_name, value, definition, added_date, added_by)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (case_id, field_name, value, definition, _today().isoformat(), actor),
        )
        return self._one(case_id, field_name, value)

    def deprecate(
        self, session: Session, case_id: int, field_name: str, value: str, reason: str, actor: str
    ) -> VocabularyEntry:
        self._sheet(session, case_id)
        self._check_field(field_name)
        rows = self._query(
            "SELECT deprecated FROM catalog_vocabulary WHERE case_id = ? AND field_name = ? AND value = ?",
            (case_id, field_name, value),
        )
        if not rows or rows[0][0]:
            raise VocabularyError(value)
        self._write(
            "UPDATE catalog_vocabulary SET deprecated = 1, deprecated_date = ?, deprecated_by = ?, deprecated_reason = ?"
            " WHERE case_id = ? AND field_name = ? AND value = ?",
            (_today().isoformat(), actor, reason, case_id, field_name, value),
        )
        return self._one(case_id, field_name, value)

    # ------------------------------------------------------------------ #
    # Private: shared with the other catalog classes
    # ------------------------------------------------------------------ #

    def _allowed_values(self, session: Session, case_id: int) -> dict[str, set[str]]:
        """Non-deprecated values per dimension, one query, for the engine."""
        self._sheet(session, case_id)
        out: dict[str, set[str]] = {f: set() for f in VOCABULARY_FIELDS}
        for field_name, value in self._query(
            "SELECT field_name, value FROM catalog_vocabulary WHERE case_id = ? AND deprecated = 0", (case_id,)
        ):
            out.setdefault(field_name, set()).add(value)
        return out

    # ------------------------------------------------------------------ #
    # Private: storage
    # ------------------------------------------------------------------ #

    @staticmethod
    def _check_field(field_name: str) -> None:
        if field_name not in VOCABULARY_FIELDS:
            raise VocabularyError(field_name)

    def _sheet(self, session: Session, case_id: int) -> None:
        """Validate session and case; copy the seed in on first use."""
        self._cases.get_case(session, case_id)
        if self._query("SELECT 1 FROM catalog_vocabulary WHERE case_id = ? LIMIT 1", (case_id,)):
            return
        try:
            rows = read_vocabulary_csv(self._seed_csv)
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        try:
            with self._db:
                self._db.executemany(
                    "INSERT OR IGNORE INTO catalog_vocabulary"
                    " (case_id, field_name, value, definition, added_date, deprecated, deprecated_date, deprecated_reason)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            case_id, r["field_name"], r["value"], r["definition"], r["added_date"] or None,
                            int(r["deprecated"].upper() == "TRUE"), r["deprecated_date"] or None, r["deprecated_reason"],
                        )
                        for r in rows
                        if r["field_name"] and r["value"]
                    ],
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _one(self, case_id: int, field_name: str, value: str) -> VocabularyEntry:
        rows = self._query(
            f"SELECT {_COLUMNS} FROM catalog_vocabulary WHERE case_id = ? AND field_name = ? AND value = ?",
            (case_id, field_name, value),
        )
        return self._entry(rows[0])

    @staticmethod
    def _entry(row: tuple) -> VocabularyEntry:
        field_name, value, definition, added, deprecated, dep_date, reason = row
        return VocabularyEntry(
            field_name=field_name,
            value=value,
            definition=definition,
            added_date=_date_from_db(added),
            deprecated=bool(deprecated),
            deprecated_date=_date_from_db(dep_date),
            deprecated_reason=reason,
        )

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _write(self, sql: str, params: tuple) -> int:
        try:
            with self._db:
                return int(self._db.execute(sql, params).lastrowid)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
