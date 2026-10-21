from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from scripts.legacy_corpus_backfill import (
    DEFAULT_FIRST_BATCH_SIZE,
    backup_database_and_settings,
    inspect_corpus,
    validate_apply_paths,
)


def _pdf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.7\nminimal test fixture\n")


def test_first_batch_default_accepts_730_pdf_files_without_changing_sources(tmp_path: Path) -> None:
    root = tmp_path / "user-selected-corpus"
    for index in range(DEFAULT_FIRST_BATCH_SIZE):
        _pdf(root / f"folder-{index % 4}" / f"document-{index}.PDF")

    report = inspect_corpus(root)

    assert report.accepted
    assert report.pdf_count == 730
    assert report.non_pdf_count == 0
    assert len(list(root.rglob("*.PDF"))) == 730


def test_expected_count_can_be_set_for_another_batch(tmp_path: Path) -> None:
    root = tmp_path / "second-batch"
    _pdf(root / "one.pdf")
    _pdf(root / "two.pdf")

    report = inspect_corpus(root, expected_pdf_count=2)

    assert report.accepted
    assert report.expected_pdf_count == 2


@pytest.mark.parametrize(
    ("files", "expected", "pdf_count", "non_pdf_count", "invalid_pdf_count"),
    [
        ({"one.pdf": b"%PDF-1.7", "notes.txt": b"label"}, 1, 1, 1, 0),
        ({"one.pdf": b"not a PDF"}, 1, 1, 0, 1),
        ({"one.pdf": b"%PDF-1.7"}, 2, 1, 0, 0),
    ],
)
def test_unaccepted_corpus_reports_each_issue(
    tmp_path: Path,
    files: dict[str, bytes],
    expected: int,
    pdf_count: int,
    non_pdf_count: int,
    invalid_pdf_count: int,
) -> None:
    root = tmp_path / "corpus"
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(content)

    report = inspect_corpus(root, expected)

    assert not report.accepted
    assert (report.pdf_count, report.non_pdf_count, report.invalid_pdf_count) == (
        pdf_count,
        non_pdf_count,
        invalid_pdf_count,
    )


def test_backup_contains_database_and_separate_settings_export(tmp_path: Path) -> None:
    database = tmp_path / "app.db"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TABLE cases (id INTEGER PRIMARY KEY);"
            "CREATE TABLE case_settings (case_id INTEGER PRIMARY KEY, settings_json TEXT NOT NULL);"
            "INSERT INTO cases VALUES (7);"
            "INSERT INTO case_settings VALUES (7, '{\"case_no\":\"case-7\"}');"
            "CREATE TABLE existing_records (value TEXT);"
            "INSERT INTO existing_records VALUES ('preserved');"
        )
    backup_dir = tmp_path / "backup"

    report = backup_database_and_settings(database, backup_dir, 7)

    assert Path(report.database_path).is_file()
    assert json.loads(Path(report.settings_path).read_text(encoding="utf-8")) == {
        "case_id": 7,
        "settings": {"case_no": "case-7"},
    }
    with sqlite3.connect(report.database_path) as connection:
        assert connection.execute("SELECT value FROM existing_records").fetchone() == ("preserved",)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT value FROM existing_records").fetchone() == ("preserved",)


def test_backup_refuses_to_overwrite_an_existing_directory(tmp_path: Path) -> None:
    database = tmp_path / "app.db"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TABLE case_settings (case_id INTEGER PRIMARY KEY, settings_json TEXT NOT NULL);"
            "INSERT INTO case_settings VALUES (1, '{}');"
        )
    backup_dir = tmp_path / "existing-backup"
    backup_dir.mkdir()

    with pytest.raises(FileExistsError):
        backup_database_and_settings(database, backup_dir, 1)


def test_apply_paths_keep_database_and_backups_outside_source(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    database = tmp_path / "app.db"
    database.touch()

    resolved_root, resolved_database, resolved_backup = validate_apply_paths(
        root, database, tmp_path / "backup"
    )

    assert resolved_root == root.resolve()
    assert resolved_database == database.resolve()
    assert resolved_backup == (tmp_path / "backup").resolve()
    (root / "app.db").touch()
    with pytest.raises(ValueError, match="database"):
        validate_apply_paths(root, root / "app.db", tmp_path / "backup")
    with pytest.raises(ValueError, match="backup"):
        validate_apply_paths(root, database, root / "backup")


def test_failed_backup_leaves_no_partial_backup_directory(tmp_path: Path) -> None:
    database = tmp_path / "app.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE case_settings (case_id INTEGER PRIMARY KEY, settings_json TEXT)")
    backup_dir = tmp_path / "backup"

    with pytest.raises(ValueError, match="no settings"):
        backup_database_and_settings(database, backup_dir, 9)

    assert not backup_dir.exists()
