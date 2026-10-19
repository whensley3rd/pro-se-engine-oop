"""Issue #11: the plaintext Anthropic API key is purged and no longer a setting."""
from __future__ import annotations

import dataclasses

from app import db
from app.models import Settings


def test_settings_has_no_api_key_field():
    assert "anthropic_api_key" not in {f.name for f in dataclasses.fields(Settings)}


def test_init_db_purges_stored_plaintext_key(temp_db):
    with db._conn() as con:
        con.execute("INSERT INTO settings(key,value) VALUES('anthropic_api_key','sk-ant-test')")
        con.execute("INSERT INTO settings(key,value) VALUES('smtp_host','smtp.example.com')")

    db.init_db()

    with db._conn() as con:
        keys = {r["key"] for r in con.execute("SELECT key FROM settings")}
    assert "anthropic_api_key" not in keys
    assert "smtp_host" in keys   # unrelated settings are untouched
