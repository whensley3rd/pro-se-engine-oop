"""SQLite-backed implementation of ``contracts.CaseRegistry``.

Shares the database file with ``ProductionAuthenticator``; sessions are
validated through the injected authenticator, never by reading its tables.
Case-number parsing is ported from ``pro-se-litigation-engine/app/caseno.py``
(spec-gate decision Q2).
"""

from __future__ import annotations

import dataclasses
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from contracts import (
    TEMPLATE_VARIABLES,
    Case,
    CaseAlreadyExistsError,
    CaseNotFoundError,
    CaseRegistry,
    CaseSettings,
    InvalidCaseNumberError,
    InvalidSettingsError,
    Session,
    StorageError,
    UserAuthenticator,
)

# year, type letters, sequence, optional 3-digit county code; any space/hyphen between parts
_CASE_NO_RE = re.compile(r"^\s*(\d{2})[\s-]*([A-Za-z]{1,4})[\s-]*(\d{1,6})(?:[\s-]*(\d{3}))?\s*$")

_COUNT_SETTINGS = ("ocr_empty_text_threshold", "ocr_low_text_threshold", "ocr_low_text_per_page_threshold")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    case_number TEXT    NOT NULL UNIQUE,
    created_at  TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS case_settings (
    case_id       INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    settings_json TEXT    NOT NULL
);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProductionCaseRegistry(CaseRegistry):
    """Case workspaces and their settings on top of SQLite.

    Args:
        db_path: Database file, normally the one ``ProductionAuthenticator`` uses.
        authenticator: Validates every session-taking call.
    """

    def __init__(self, db_path: str | Path, authenticator: UserAuthenticator) -> None:
        self._auth = authenticator
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def canonical_case_number(self, text: str) -> str:
        m = _CASE_NO_RE.match(text or "")
        if not m:
            raise InvalidCaseNumberError(text)
        year, kind, seq, county = m.groups()
        canonical = f"{year}{kind.upper()}{int(seq):06d}"
        return f"{canonical}-{county}" if county else canonical

    def create_case(self, session: Session, case_number: str) -> Case:
        self._auth.current_user(session)
        canonical = self.canonical_case_number(case_number)
        created = _now()
        try:
            with self._db:
                cur = self._db.execute(
                    "INSERT INTO cases (case_number, created_at) VALUES (?, ?)",
                    (canonical, created.isoformat()),
                )
                case_id = int(cur.lastrowid)
                self._db.execute(
                    "INSERT INTO case_settings (case_id, settings_json) VALUES (?, ?)",
                    (case_id, self._dump(CaseSettings(case_no=canonical))),
                )
        except sqlite3.IntegrityError as exc:
            raise CaseAlreadyExistsError(canonical) from exc
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        return Case(id=case_id, case_number=canonical, created_at=created)

    def cases(self, session: Session) -> list[Case]:
        self._auth.current_user(session)
        rows = self._query("SELECT id, case_number, created_at FROM cases ORDER BY id")
        return [self._case(row) for row in rows]

    def get_case(self, session: Session, case_id: int) -> Case:
        self._auth.current_user(session)
        rows = self._query("SELECT id, case_number, created_at FROM cases WHERE id = ?", (case_id,))
        if not rows:
            raise CaseNotFoundError(case_id)
        return self._case(rows[0])

    def settings(self, session: Session, case_id: int) -> CaseSettings:
        self.get_case(session, case_id)
        rows = self._query("SELECT settings_json FROM case_settings WHERE case_id = ?", (case_id,))
        return self._load(rows[0][0]) if rows else CaseSettings()

    def update_settings(self, session: Session, case_id: int, settings: CaseSettings) -> CaseSettings:
        self.get_case(session, case_id)
        self._validate(settings)
        stored = dataclasses.replace(
            settings, **{name: getattr(settings, name).strip() for name in TEMPLATE_VARIABLES}
        )
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO case_settings (case_id, settings_json) VALUES (?, ?)"
                    " ON CONFLICT(case_id) DO UPDATE SET settings_json = excluded.settings_json",
                    (case_id, self._dump(stored)),
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        return stored

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    @staticmethod
    def _case(row: tuple) -> Case:
        case_id, number, created_at = row
        return Case(id=int(case_id), case_number=number, created_at=datetime.fromisoformat(created_at))

    @staticmethod
    def _dump(settings: CaseSettings) -> str:
        return json.dumps(dataclasses.asdict(settings), sort_keys=True)

    @staticmethod
    def _load(text: str) -> CaseSettings:
        known = {f.name for f in dataclasses.fields(CaseSettings)}
        return CaseSettings(**{k: v for k, v in json.loads(text).items() if k in known})

    @staticmethod
    def _validate(settings: CaseSettings) -> None:
        if not 0.0 <= settings.confidence_threshold <= 1.0:
            raise InvalidSettingsError("confidence_threshold")
        for name in _COUNT_SETTINGS:
            if getattr(settings, name) < 0:
                raise InvalidSettingsError(name)
        if settings.first_pages_ocr_window < 1:
            raise InvalidSettingsError("first_pages_ocr_window")
