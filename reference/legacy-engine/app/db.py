"""SQLite persistence layer for NC Pro-Se Litigation Engine."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Generator, List, Optional

from app.models import (
    CaseRecord, ChangeRecord, RunRecord, SavedSearch, Settings,
)

_DB_PATH = Path.home() / ".pro-se-litigation-engine" / "records.db"


def get_db_path() -> Path:
    return _DB_PATH


def set_db_path(path: Path) -> None:
    global _DB_PATH
    _DB_PATH = path


@contextmanager
def _conn() -> Generator[sqlite3.Connection, None, None]:
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(_DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS saved_searches (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    mode               TEXT NOT NULL,
    label              TEXT NOT NULL,
    params             TEXT NOT NULL,
    primary_case_no    TEXT NOT NULL DEFAULT '',
    tracked_party      TEXT NOT NULL DEFAULT '',
    tracked_party_role TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL,
    last_run_at        TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id    INTEGER NOT NULL REFERENCES saved_searches(id),
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    cases_seen   INTEGER NOT NULL DEFAULT 0,
    changes_found INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'running',
    error_msg    TEXT
);

CREATE TABLE IF NOT EXISTS cases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    search_id     INTEGER NOT NULL REFERENCES saved_searches(id),
    case_number   TEXT NOT NULL,
    style         TEXT NOT NULL DEFAULT '',
    case_type     TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT '',
    filed_date    TEXT NOT NULL DEFAULT '',
    location      TEXT NOT NULL DEFAULT '',
    judge         TEXT NOT NULL DEFAULT '',
    events_json   TEXT NOT NULL DEFAULT '[]',
    detail_hash   TEXT NOT NULL DEFAULT '',
    row_hash      TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    baseline_run  INTEGER NOT NULL DEFAULT 0,
    UNIQUE(search_id, case_number)
);

CREATE TABLE IF NOT EXISTS changes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES runs(id),
    case_number  TEXT NOT NULL,
    change_type  TEXT NOT NULL,
    old_value    TEXT,
    new_value    TEXT,
    detected_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intake_patterns (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern_key  TEXT NOT NULL UNIQUE,
    doc_type     TEXT NOT NULL,
    party        TEXT NOT NULL DEFAULT '',
    account_name TEXT NOT NULL DEFAULT '',
    source_hint  TEXT NOT NULL DEFAULT '',
    use_count    INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recent_inputs (
    field_name   TEXT NOT NULL,
    value        TEXT NOT NULL,
    last_used    TEXT NOT NULL,
    use_count    INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY  (field_name, value)
);

CREATE TABLE IF NOT EXISTS scan_cache (
    file_path        TEXT PRIMARY KEY,
    mtime            REAL    NOT NULL,
    size             INTEGER NOT NULL,
    doc_type         TEXT    NOT NULL DEFAULT 'unknown',
    detected_date    TEXT    NOT NULL DEFAULT '',
    detected_case_no TEXT    NOT NULL DEFAULT '',
    party            TEXT    NOT NULL DEFAULT '',
    account_name     TEXT    NOT NULL DEFAULT '',
    confidence       TEXT    NOT NULL DEFAULT 'low',
    needs_review     INTEGER NOT NULL DEFAULT 1,
    notes            TEXT    NOT NULL DEFAULT '',
    page_text        TEXT    NOT NULL DEFAULT '',
    proposed_name    TEXT    NOT NULL DEFAULT '',
    proposed_folder  TEXT    NOT NULL DEFAULT '',
    cached_at        TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS gmail_imports (
    message_id   TEXT PRIMARY KEY,
    thread_id    TEXT NOT NULL DEFAULT '',
    subject      TEXT NOT NULL DEFAULT '',
    from_addr    TEXT NOT NULL DEFAULT '',
    to_addr      TEXT NOT NULL DEFAULT '',
    date_str     TEXT NOT NULL DEFAULT '',
    direction    TEXT NOT NULL DEFAULT 'inbound',
    imported_at  TEXT NOT NULL,
    files_json   TEXT NOT NULL DEFAULT '[]'
);
"""


def init_db() -> None:
    with _conn() as con:
        con.executescript(SCHEMA)
        # Migrate: add new columns to saved_searches if they don't exist
        for col, default in [
            ('primary_case_no', "''"),
            ('tracked_party', "''"),
            ('tracked_party_role', "''"),
        ]:
            try:
                con.execute(
                    f"ALTER TABLE saved_searches ADD COLUMN {col} TEXT NOT NULL DEFAULT {default}"
                )
            except Exception:
                pass  # column already exists
        # Issue #11: the Anthropic API key used to be stored in plaintext here.
        # Nothing read it; any future use must take ANTHROPIC_API_KEY from the
        # environment. Purge the stored value.
        con.execute("DELETE FROM settings WHERE key = 'anthropic_api_key'")


# ---------------------------------------------------------------------------
# SavedSearch
# ---------------------------------------------------------------------------

def upsert_search(s: SavedSearch) -> int:
    with _conn() as con:
        if s.id is None:
            cur = con.execute(
                """INSERT INTO saved_searches
                   (mode, label, params, primary_case_no, tracked_party, tracked_party_role,
                    created_at, last_run_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (s.mode, s.label, json.dumps(s.params),
                 s.primary_case_no, s.tracked_party, s.tracked_party_role,
                 s.created_at, s.last_run_at),
            )
            return cur.lastrowid
        else:
            con.execute(
                """UPDATE saved_searches
                   SET mode=?, label=?, params=?,
                       primary_case_no=?, tracked_party=?, tracked_party_role=?,
                       last_run_at=?
                   WHERE id=?""",
                (s.mode, s.label, json.dumps(s.params),
                 s.primary_case_no, s.tracked_party, s.tracked_party_role,
                 s.last_run_at, s.id),
            )
            return s.id


def get_searches() -> List[SavedSearch]:
    with _conn() as con:
        rows = con.execute("SELECT * FROM saved_searches ORDER BY id").fetchall()
    return [_row_to_search(r) for r in rows]


def get_search(search_id: int) -> Optional[SavedSearch]:
    with _conn() as con:
        row = con.execute("SELECT * FROM saved_searches WHERE id=?", (search_id,)).fetchone()
    return _row_to_search(row) if row else None


def delete_search(search_id: int) -> None:
    with _conn() as con:
        # Cascade manually — FK constraints block direct delete
        run_ids = [r[0] for r in con.execute(
            "SELECT id FROM runs WHERE search_id=?", (search_id,)).fetchall()]
        if run_ids:
            placeholders = ",".join("?" * len(run_ids))
            con.execute(f"DELETE FROM changes WHERE run_id IN ({placeholders})", run_ids)
        con.execute("DELETE FROM runs WHERE search_id=?", (search_id,))
        con.execute("DELETE FROM cases WHERE search_id=?", (search_id,))
        con.execute("DELETE FROM saved_searches WHERE id=?", (search_id,))


def _row_to_search(row: sqlite3.Row) -> SavedSearch:
    # Use dict access with fallback for columns that may not exist in older DBs
    row_dict = dict(row)
    return SavedSearch(
        id=row_dict["id"],
        mode=row_dict["mode"],
        label=row_dict["label"],
        params=json.loads(row_dict["params"]),
        primary_case_no=row_dict.get("primary_case_no", ""),
        tracked_party=row_dict.get("tracked_party", ""),
        tracked_party_role=row_dict.get("tracked_party_role", ""),
        created_at=row_dict["created_at"],
        last_run_at=row_dict["last_run_at"],
    )


# ---------------------------------------------------------------------------
# RunRecord
# ---------------------------------------------------------------------------

def create_run(r: RunRecord) -> int:
    with _conn() as con:
        cur = con.execute(
            "INSERT INTO runs(search_id,started_at,finished_at,cases_seen,changes_found,status,error_msg) VALUES(?,?,?,?,?,?,?)",
            (r.search_id, r.started_at, r.finished_at, r.cases_seen, r.changes_found, r.status, r.error_msg),
        )
        return cur.lastrowid


def update_run(run_id: int, **kwargs) -> None:
    allowed = {"finished_at", "cases_seen", "changes_found", "status", "error_msg"}
    fields = {k: v for k, v in kwargs.items() if k in allowed}
    if not fields:
        return
    sets = ", ".join(f"{k}=?" for k in fields)
    with _conn() as con:
        con.execute(f"UPDATE runs SET {sets} WHERE id=?", (*fields.values(), run_id))


STALE_RUN_MSG = "Interrupted: app closed before run finished"


def mark_stale_runs() -> int:
    """Mark runs still 'running' as 'error'. Call at app start, when no worker
    can be running, so a killed run never stays 'running' forever (issue #17).
    Returns how many rows changed."""
    with _conn() as con:
        cur = con.execute(
            "UPDATE runs SET status='error', error_msg=?, finished_at=? WHERE status='running'",
            (STALE_RUN_MSG, datetime.now().isoformat()),
        )
        return cur.rowcount


def get_runs(search_id: int) -> List[RunRecord]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM runs WHERE search_id=? ORDER BY id DESC", (search_id,)
        ).fetchall()
    return [_row_to_run(r) for r in rows]


def _row_to_run(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        id=row["id"],
        search_id=row["search_id"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        cases_seen=row["cases_seen"],
        changes_found=row["changes_found"],
        status=row["status"],
        error_msg=row["error_msg"],
    )


# ---------------------------------------------------------------------------
# CaseRecord
# ---------------------------------------------------------------------------

def upsert_case(c: CaseRecord) -> int:
    """Insert or update; returns the row id."""
    c.refresh_hashes()
    with _conn() as con:
        existing = con.execute(
            "SELECT id FROM cases WHERE search_id=? AND case_number=?",
            (c.search_id, c.case_number),
        ).fetchone()
        if existing is None:
            cur = con.execute(
                """INSERT INTO cases
                   (search_id,case_number,style,case_type,status,filed_date,location,judge,
                    events_json,detail_hash,row_hash,first_seen_at,last_seen_at,baseline_run)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (c.search_id, c.case_number, c.style, c.case_type, c.status,
                 c.filed_date, c.location, c.judge,
                 c.events_json, c.detail_hash, c.row_hash,
                 c.first_seen_at, c.last_seen_at, c.baseline_run),
            )
            return cur.lastrowid
        else:
            con.execute(
                """UPDATE cases SET style=?,case_type=?,status=?,filed_date=?,location=?,judge=?,
                   events_json=?,detail_hash=?,row_hash=?,last_seen_at=?,baseline_run=?
                   WHERE id=?""",
                (c.style, c.case_type, c.status, c.filed_date, c.location, c.judge,
                 c.events_json, c.detail_hash, c.row_hash,
                 c.last_seen_at, c.baseline_run,
                 existing["id"]),
            )
            return existing["id"]


def get_cases(search_id: int) -> List[CaseRecord]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM cases WHERE search_id=? ORDER BY filed_date DESC, case_number",
            (search_id,),
        ).fetchall()
    return [_row_to_case(r) for r in rows]


def get_case(search_id: int, case_number: str) -> Optional[CaseRecord]:
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM cases WHERE search_id=? AND case_number=?",
            (search_id, case_number),
        ).fetchone()
    return _row_to_case(row) if row else None


def set_baseline(search_id: int, run_id: int) -> None:
    """Mark all cases for this search that have no baseline yet."""
    with _conn() as con:
        con.execute(
            "UPDATE cases SET baseline_run=? WHERE search_id=? AND baseline_run=0",
            (run_id, search_id),
        )


def _row_to_case(row: sqlite3.Row) -> CaseRecord:
    return CaseRecord(
        id=row["id"],
        search_id=row["search_id"],
        case_number=row["case_number"],
        style=row["style"],
        case_type=row["case_type"],
        status=row["status"],
        filed_date=row["filed_date"],
        location=row["location"],
        judge=row["judge"],
        events_json=row["events_json"],
        detail_hash=row["detail_hash"],
        row_hash=row["row_hash"],
        first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"],
        baseline_run=row["baseline_run"],
    )


# ---------------------------------------------------------------------------
# ChangeRecord
# ---------------------------------------------------------------------------

def insert_change(c: ChangeRecord) -> int:
    with _conn() as con:
        cur = con.execute(
            "INSERT INTO changes(run_id,case_number,change_type,old_value,new_value,detected_at) VALUES(?,?,?,?,?,?)",
            (c.run_id, c.case_number, c.change_type, c.old_value, c.new_value, c.detected_at),
        )
        return cur.lastrowid


def get_changes(run_id: Optional[int] = None, search_id: Optional[int] = None) -> List[ChangeRecord]:
    with _conn() as con:
        if run_id is not None:
            rows = con.execute(
                "SELECT * FROM changes WHERE run_id=? ORDER BY id", (run_id,)
            ).fetchall()
        elif search_id is not None:
            rows = con.execute(
                """SELECT ch.* FROM changes ch
                   JOIN runs r ON ch.run_id=r.id
                   WHERE r.search_id=?
                   ORDER BY ch.id DESC""",
                (search_id,),
            ).fetchall()
        else:
            rows = con.execute("SELECT * FROM changes ORDER BY id DESC").fetchall()
    return [_row_to_change(r) for r in rows]


def _row_to_change(row: sqlite3.Row) -> ChangeRecord:
    return ChangeRecord(
        id=row["id"],
        run_id=row["run_id"],
        case_number=row["case_number"],
        change_type=row["change_type"],
        old_value=row["old_value"],
        new_value=row["new_value"],
        detected_at=row["detected_at"],
    )


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def load_settings() -> Settings:
    with _conn() as con:
        rows = con.execute("SELECT key,value FROM settings").fetchall()
    kv = {r["key"]: r["value"] for r in rows}
    s = Settings()
    for attr in vars(s):
        if attr in kv:
            val = kv[attr]
            default = getattr(s, attr)
            if isinstance(default, int):
                setattr(s, attr, int(val))
            elif isinstance(default, float):
                setattr(s, attr, float(val))
            else:
                setattr(s, attr, val)
    return s


def save_settings(s: Settings) -> None:
    rows = [(k, str(v)) for k, v in vars(s).items()]
    with _conn() as con:
        con.executemany(
            "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            rows,
        )


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------

def has_baseline(search_id: int) -> bool:
    with _conn() as con:
        row = con.execute(
            "SELECT 1 FROM cases WHERE search_id=? AND baseline_run>0 LIMIT 1",
            (search_id,),
        ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Intake Pattern Library
# ---------------------------------------------------------------------------

def save_pattern(pattern_key: str, doc_type: str, party: str = '',
                 account_name: str = '', source_hint: str = '') -> None:
    now = datetime.now().isoformat()
    with _conn() as con:
        con.execute(
            """INSERT INTO intake_patterns
               (pattern_key, doc_type, party, account_name, source_hint,
                use_count, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 1, ?, ?)
               ON CONFLICT(pattern_key) DO UPDATE SET
                 doc_type=excluded.doc_type,
                 party=excluded.party,
                 account_name=excluded.account_name,
                 use_count=use_count+1,
                 updated_at=excluded.updated_at""",
            (pattern_key, doc_type, party, account_name, source_hint, now, now),
        )


def match_pattern(pattern_key: str) -> Optional[dict]:
    """Return best matching pattern dict or None."""
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM intake_patterns WHERE pattern_key=? ORDER BY use_count DESC LIMIT 1",
            (pattern_key,),
        ).fetchone()
    if row:
        return dict(row)
    return None


def get_all_patterns() -> List[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM intake_patterns ORDER BY use_count DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def delete_pattern(pattern_key: str) -> None:
    with _conn() as con:
        con.execute("DELETE FROM intake_patterns WHERE pattern_key=?", (pattern_key,))


# ---------------------------------------------------------------------------
# Recent input history (autocomplete)
# ---------------------------------------------------------------------------

def save_recent(field_name: str, value: str) -> None:
    """Record that value was used for field_name."""
    if not value or not value.strip():
        return
    now = datetime.now().isoformat()
    with _conn() as con:
        con.execute(
            """INSERT INTO recent_inputs (field_name, value, last_used, use_count)
               VALUES (?, ?, ?, 1)
               ON CONFLICT(field_name, value) DO UPDATE SET
                 last_used=excluded.last_used,
                 use_count=use_count+1""",
            (field_name, value.strip(), now),
        )


def get_recent(field_name: str, limit: int = 20) -> List[str]:
    """Return recent values for field_name, most recently used first."""
    with _conn() as con:
        rows = con.execute(
            """SELECT value FROM recent_inputs
               WHERE field_name=?
               ORDER BY last_used DESC LIMIT ?""",
            (field_name, limit),
        ).fetchall()
    return [r[0] for r in rows]


# ---------------------------------------------------------------------------
# Gmail Imports
# ---------------------------------------------------------------------------

def has_gmail_import(message_id: str) -> bool:
    with _conn() as con:
        row = con.execute(
            "SELECT 1 FROM gmail_imports WHERE message_id=?", (message_id,)
        ).fetchone()
    return row is not None


def prune_missing_gmail_imports() -> int:
    """Delete DB records whose files no longer exist on disk.
    Returns the number of records removed so callers can report it.
    """
    with _conn() as con:
        rows = con.execute("SELECT message_id, files_json FROM gmail_imports").fetchall()
    to_delete = []
    for row in rows:
        files = json.loads(row['files_json'] or '[]')
        if not files or not any(Path(f).exists() for f in files):
            to_delete.append(row['message_id'])
    if to_delete:
        with _conn() as con:
            con.executemany(
                "DELETE FROM gmail_imports WHERE message_id=?",
                [(mid,) for mid in to_delete],
            )
    return len(to_delete)


def save_gmail_import(meta: dict) -> None:
    now = datetime.now().isoformat()
    with _conn() as con:
        con.execute(
            """INSERT INTO gmail_imports
               (message_id, thread_id, subject, from_addr, to_addr,
                date_str, direction, imported_at, files_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(message_id) DO UPDATE SET
                 imported_at=excluded.imported_at,
                 files_json=excluded.files_json""",
            (meta.get('message_id', ''), meta.get('thread_id', ''),
             meta.get('subject', ''),    meta.get('from_addr', ''),
             meta.get('to_addr', ''),    meta.get('date_str', ''),
             meta.get('direction', 'inbound'), now,
             json.dumps(meta.get('files', []))),
        )


# ---------------------------------------------------------------------------
# Scan Cache
# ---------------------------------------------------------------------------

def get_scan_cache(file_path: str, mtime: float, size: int) -> Optional[dict]:
    """Return cached scan result if file is unchanged, else None."""
    with _conn() as con:
        row = con.execute(
            "SELECT * FROM scan_cache WHERE file_path=? AND mtime=? AND size=?",
            (file_path, mtime, size),
        ).fetchone()
    return dict(row) if row else None


def save_scan_cache(data: dict) -> None:
    now = datetime.now().isoformat()
    with _conn() as con:
        con.execute(
            """INSERT INTO scan_cache
               (file_path,mtime,size,doc_type,detected_date,detected_case_no,
                party,account_name,confidence,needs_review,notes,page_text,
                proposed_name,proposed_folder,cached_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(file_path) DO UPDATE SET
                 mtime=excluded.mtime, size=excluded.size,
                 doc_type=excluded.doc_type, detected_date=excluded.detected_date,
                 detected_case_no=excluded.detected_case_no, party=excluded.party,
                 account_name=excluded.account_name, confidence=excluded.confidence,
                 needs_review=excluded.needs_review, notes=excluded.notes,
                 page_text=excluded.page_text, proposed_name=excluded.proposed_name,
                 proposed_folder=excluded.proposed_folder, cached_at=excluded.cached_at""",
            (data['file_path'], data['mtime'], data['size'],
             data.get('doc_type','unknown'), data.get('detected_date',''),
             data.get('detected_case_no',''), data.get('party',''),
             data.get('account_name',''), data.get('confidence','low'),
             1 if data.get('needs_review', True) else 0,
             data.get('notes',''), data.get('page_text',''),
             data.get('proposed_name',''), data.get('proposed_folder',''), now),
        )


def clear_scan_cache() -> None:
    with _conn() as con:
        con.execute("DELETE FROM scan_cache")


def get_gmail_imports(limit: int = 1000) -> List[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM gmail_imports ORDER BY date_str DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]
