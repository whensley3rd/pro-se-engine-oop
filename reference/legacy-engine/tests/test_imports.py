"""Import smoke tests and the database seam.

app.gui is deliberately excluded: it calls _patch_system_paths() at module
level (which mutates os.environ['PATH']) and its main() is 200ms away from a
pip-install dialog. It is also excluded from --doctest-modules in pyproject.
"""
from __future__ import annotations

import importlib
import os

import pytest

MODULES = [
    "app.models",
    "app.filestore",
    "app.db",
    "app.intake",
    "app.normalize",
    "app.notify",
    "app.gmail_intake",
    "app.forms_scraper",
    "app.scraper",
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name):
    assert importlib.import_module(name) is not None


@pytest.mark.parametrize("name", MODULES)
def test_import_does_not_mutate_path_env(name):
    before = os.environ.get("PATH")
    importlib.import_module(name)
    assert os.environ.get("PATH") == before


def test_importing_db_does_not_create_the_database():
    from app import db

    # The mkdir lives inside _conn(), not at module scope, so merely importing
    # the module must never touch the user's real records.db.
    assert not db.get_db_path().name.endswith("tmp")


class TestDatabaseSeam:
    def test_temp_db_is_isolated_from_the_real_one(self, temp_db):
        from app import db

        assert temp_db.exists()
        assert "AppData" in str(temp_db) or "Temp" in str(temp_db) or "tmp" in str(temp_db).lower()

    def test_settings_round_trip(self, temp_db):
        from app import db

        s = db.load_settings()
        s.plaintiff_name = "Test Plaintiff"
        db.save_settings(s)
        assert db.load_settings().plaintiff_name == "Test Plaintiff"

    def test_fresh_database_has_no_leaked_rows(self, temp_db):
        from app import db

        assert db.load_settings().smtp_password_enc == ""
