"""Shared fixtures.

Two things every test in this suite depends on:

1. The real SQLite database lives at ~/.pro-se-litigation-engine/records.db and
   holds live case data. `app.db.set_db_path` is the seam that redirects it, so
   `temp_db` points the module at a tmp_path copy of the schema. No mocking —
   these are real queries against a real (empty) database.
2. PRO_SE_ENGINE_MASTER_KEY may be set in the developer's environment. Crypto
   tests assert on its absence, so it is cleared for every test.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, notify


@pytest.fixture(autouse=True)
def _no_ambient_master_key(monkeypatch):
    """Keep an ambient env var from making the notify tests pass by accident."""
    monkeypatch.delenv(notify._MASTER_ENV_VAR, raising=False)


@pytest.fixture
def temp_db(tmp_path):
    """Redirect app.db at an empty database in tmp_path and initialize it."""
    original = db.get_db_path()
    db.set_db_path(tmp_path / "records.db")
    db.init_db()
    yield db.get_db_path()
    db.set_db_path(original)
