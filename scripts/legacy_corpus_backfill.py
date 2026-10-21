"""Dry-run-first intake for the first legacy PDF corpus batch.

Run with ``python -m scripts.legacy_corpus_backfill --help``. This command
records files in the current inventory only; classification and promotion
remain separate, human-gated application workflows.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sqlite3
import sys
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

from contracts import SourceContext
from contracts.errors import AppError
from src.features.auth import ProductionAuthenticator
from src.features.cases import ProductionCaseRegistry
from src.features.intake import ProductionFileIntake

DEFAULT_FIRST_BATCH_SIZE = 730
PDF_HEADER_WINDOW = 1024


@dataclass(frozen=True)
class CorpusReport:
    source_root: str
    expected_pdf_count: int
    pdf_count: int
    non_pdf_count: int
    invalid_pdf_count: int

    @property
    def accepted(self) -> bool:
        return (
            self.pdf_count == self.expected_pdf_count
            and self.non_pdf_count == 0
            and self.invalid_pdf_count == 0
        )


@dataclass(frozen=True)
class BackupReport:
    database_path: str
    settings_path: str


def inspect_corpus(source_root: Path, expected_pdf_count: int = DEFAULT_FIRST_BATCH_SIZE) -> CorpusReport:
    """Count regular files without following symlinks or changing the source."""
    if expected_pdf_count < 1:
        raise ValueError("expected PDF count must be positive")
    root = source_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("source root must be a directory")

    pdf_count = non_pdf_count = invalid_pdf_count = 0

    def raise_walk_error(error: OSError) -> None:
        raise error

    for directory, directory_names, filenames in os.walk(root, followlinks=False, onerror=raise_walk_error):
        parent = Path(directory)
        directory_names[:] = sorted(
            name for name in directory_names if not (parent / name).is_symlink()
        )
        for filename in filenames:
            path = parent / filename
            if path.is_symlink() or not path.is_file():
                continue
            if path.suffix.casefold() != ".pdf":
                non_pdf_count += 1
                continue
            pdf_count += 1
            with path.open("rb") as file:
                if b"%PDF-" not in file.read(PDF_HEADER_WINDOW):
                    invalid_pdf_count += 1

    return CorpusReport(str(root), expected_pdf_count, pdf_count, non_pdf_count, invalid_pdf_count)


def backup_database_and_settings(db_path: Path, backup_dir: Path, case_id: int) -> BackupReport:
    """Make a consistent SQLite snapshot and a separate case-settings export."""
    source = db_path.resolve(strict=True)
    destination = backup_dir.resolve()
    if not source.is_file():
        raise ValueError("database path must be a file")
    if destination == source or source.is_relative_to(destination):
        raise ValueError("backup directory cannot contain or replace the database")
    if destination.exists():
        raise FileExistsError(f"backup directory already exists: {destination}")

    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    database_backup = destination / "database-before-backfill.sqlite3"
    settings_backup = destination / f"case-{case_id}-settings.json"
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            tables = {
                row[0]
                for row in original.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            if "case_settings" not in tables:
                raise ValueError("database has no case settings to back up")
            row = original.execute(
                "SELECT settings_json FROM case_settings WHERE case_id = ?", (case_id,)
            ).fetchone()
            if row is None:
                raise ValueError(f"case {case_id} has no settings to back up")
            settings = json.loads(row[0])
            with closing(sqlite3.connect(database_backup)) as copy:
                original.backup(copy)
                if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("database backup failed integrity check")
        settings_backup.write_text(
            json.dumps({"case_id": case_id, "settings": settings}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.chmod(database_backup, 0o600)
        os.chmod(settings_backup, 0o600)
    except Exception:
        for path in (database_backup, settings_backup):
            path.unlink(missing_ok=True)
        destination.rmdir()
        raise

    return BackupReport(str(database_backup), str(settings_backup))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True, help="the user-confirmed legacy PDF tree")
    parser.add_argument(
        "--expected-pdf-count",
        type=int,
        default=DEFAULT_FIRST_BATCH_SIZE,
        help=f"required PDF count (default: first batch of {DEFAULT_FIRST_BATCH_SIZE}; set explicitly for later batches)",
    )
    parser.add_argument("--apply", action="store_true", help="back up first, then record files in the inventory")
    parser.add_argument("--db", type=Path, help="existing application SQLite database (required with --apply)")
    parser.add_argument("--case-id", type=int, help="existing case/workspace id (required with --apply)")
    parser.add_argument("--backup-dir", type=Path, help="new, empty backup directory (required with --apply)")
    return parser


def validate_apply_paths(source_root: Path, db_path: Path, backup_dir: Path) -> tuple[Path, Path, Path]:
    """Resolve explicit apply paths and keep every output outside the originals."""
    root = source_root.resolve(strict=True)
    database = db_path.resolve(strict=True)
    backup = backup_dir.resolve()
    if not root.is_dir():
        raise ValueError("source root must be a directory")
    if not database.is_file():
        raise ValueError("application database must be a file")
    if database.is_relative_to(root):
        raise ValueError("application database must not be inside the source corpus")
    if backup.is_relative_to(root):
        raise ValueError("backup directory must not be inside the source corpus")
    return root, database, backup


def _apply_intake(source_root: Path, db_path: Path, case_id: int, backup_dir: Path) -> dict[str, object]:
    root, database, backup_dir = validate_apply_paths(source_root, db_path, backup_dir)
    backup = backup_database_and_settings(database, backup_dir, case_id)

    authenticator = ProductionAuthenticator(database)
    cases = ProductionCaseRegistry(database, authenticator)
    intake = ProductionFileIntake(database, authenticator, cases)
    username = input("Application username: ").strip()
    password = getpass.getpass("Application password: ")
    session = authenticator.login(username, password)
    try:
        cases.get_case(session, case_id)
        batch = intake.intake(session, case_id, str(root), SourceContext.LOCAL_DISK)
    finally:
        authenticator.logout(session)

    return {
        "backup": asdict(backup),
        "batch": asdict(batch),
        "classification_started": False,
        "legacy_classifications_imported": False,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        report = inspect_corpus(args.source_root, args.expected_pdf_count)
        print(json.dumps({**asdict(report), "accepted": report.accepted}, indent=2))
        if not report.accepted:
            print("Corpus did not meet the expected all-PDF count; no changes made.", file=sys.stderr)
            return 2
        if not args.apply:
            print("Dry run only; no database was opened or changed.")
            return 0
        if args.db is None or args.case_id is None or args.backup_dir is None:
            parser.error("--apply requires --db, --case-id, and --backup-dir")
        result = _apply_intake(args.source_root, args.db, args.case_id, args.backup_dir)
        print(json.dumps(result, default=str, indent=2))
        return 0
    except (AppError, OSError, sqlite3.Error, ValueError) as error:
        print(f"Backfill stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
