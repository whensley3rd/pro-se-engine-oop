"""openpyxl + SQLite implementation of ``contracts.CaseLedger``.

The catalog tables are the cache; the workbook is the record. ``ledger_sync``
remembers each row's digest at the previous sync, which is what tells an Excel
edit apart from an application change.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils.exceptions import InvalidFileException

from contracts import (
    CATALOG_SHEETS,
    DOC_STATUSES,
    LEDGER_FILENAME,
    CaseLedger,
    CaseRegistry,
    CaseSettings,
    InvalidSettingsError,
    LedgerIssue,
    LedgerIssueCode,
    LedgerLockedError,
    LedgerNotConfiguredError,
    LedgerReport,
    LedgerSheetError,
    LedgerStatus,
    LedgerTemplateError,
    LogAction,
    RunStatus,
    Session,
    StorageError,
)
from src.features.catalog_engine import CATALOG_SCHEMA, insert_decision, parse_id
from src.features.classifier import _RUN_COLUMNS, ProductionClassifier
from src.features.intake import _BATCH_COLUMNS, _FILE_COLUMNS, _SCHEMA as _INTAKE_SCHEMA, ProductionFileIntake
from src.features.proposals import (
    _DOC_COLUMNS,
    _LOG_COLUMNS,
    _PROPOSAL_COLUMNS,
    _row_to_doc,
    _row_to_log,
    _row_to_proposal,
)
from src.features.rules import _COLUMNS as _RULE_COLUMNS, _row_to_rule
from src.features.vocabulary import ProductionVocabulary

_SYNC_SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger_sync (
    case_id INTEGER NOT NULL,
    sheet   TEXT    NOT NULL,
    row_id  TEXT    NOT NULL,
    digest  TEXT    NOT NULL,
    PRIMARY KEY (case_id, sheet, row_id)
);
"""

#: Sheet to cache table, in the order that satisfies references. The log is
#: last so entries made while syncing reach the workbook in the same pass.
_TABLES = (
    ("Intake_Batches", "intake_batches"),
    ("File_Inventory", "intake_files"),
    ("Runs", "catalog_runs"),
    ("Vocabulary", "catalog_vocabulary"),
    ("Rules", "catalog_rules"),
    ("Doc_Proposals", "catalog_proposals"),
    ("Doc_Inventory", "catalog_inventory"),
    ("Decision_Log", "catalog_decision_log"),
)
#: The application's own records: an edit is written back, never read in.
_APP_OWNED = ("Intake_Batches", "Runs", "Rules", "Decision_Log")
#: Rows a feature can recreate under new ids before a sync: vocabulary is
#: reseeded, rules are re-read from their files. Matched by these columns.
_LOGICAL_KEYS = {"catalog_vocabulary": ("field_name", "value"), "catalog_rules": ("rule_id", "version")}
_EXCERPT_HEADER = ("excerpt_id", "doc_id", "page_range", "notes")
#: Machine paths are how the workbook is found, so they are not read from it.
_LOCAL_SETTINGS = ("original_ledger_path", "working_ledger_path", "workspace_path")
_CASE_KEY = "_case"
_VOCABULARY_COLUMNS = "field_name, value, definition, added_date, deprecated, deprecated_date, deprecated_reason"
_CELL_LIMIT = 32767
#: Package parts openpyxl drops or damages when it saves.
_UNSUPPORTED_PARTS = (
    "xl/drawings/", "xl/media/", "xl/charts/", "xl/chartsheets/", "xl/pivot", "xl/slicer", "xl/vbaProject",
    "xl/threadedComments/", "xl/diagrams/", "xl/ctrlProps/", "xl/embeddings/", "customXml/",
)


def _canon(value: object) -> str:
    """The text a value has after one trip through a cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        midnight = not (value.hour or value.minute or value.second or value.microsecond)
        return value.date().isoformat() if midnight and value.tzinfo is None else value.isoformat()
    return str(value)


def _digest(values: list) -> str:
    return hashlib.sha256(json.dumps([_canon(v) for v in values]).encode("utf-8")).hexdigest()


def _put(sheet, row: int, column: int, value: object) -> None:
    cell = sheet.cell(row=row, column=column)
    cell.value = None if value == "" else value
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"  # text, never a formula


def _writable(value: object) -> bool:
    return not isinstance(value, str) or (len(value) <= _CELL_LIMIT and not ILLEGAL_CHARACTERS_RE.search(value))


def _check_package(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as package:
            for name in package.namelist():
                if name.startswith(_UNSUPPORTED_PARTS):
                    raise LedgerTemplateError(name)
                if name.startswith("xl/worksheets/") and name.endswith(".xml") and b"<extLst" in package.read(name):
                    raise LedgerTemplateError(name)
    except (OSError, zipfile.BadZipFile) as exc:
        raise LedgerTemplateError(str(path)) from exc


class _Pass:
    """Counters and issues of one reconciliation."""

    def __init__(self) -> None:
        self.written = 0
        self.read_back = 0
        self.pending = 0
        self.changed_book = False
        self.issues: list[LedgerIssue] = []

    def issue(self, sheet: str, record_id: object, code: LedgerIssueCode) -> None:
        self.issues.append(LedgerIssue(sheet, str(record_id), code))


class ProductionCaseLedger(CaseLedger):
    """Keeps one case's catalog rows and its Excel working copy in step.

    Args:
        db_path: Database file shared with the other production features.
        cases: Validates the session, resolves the case and holds its settings.
    """

    def __init__(self, db_path: str | Path, cases: CaseRegistry) -> None:
        self._cases = cases
        try:
            self._db = sqlite3.connect(str(db_path), isolation_level=None)
            self._db.executescript(CATALOG_SCHEMA + _INTAKE_SCHEMA + _SYNC_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def sync(self, session: Session, case_id: int) -> LedgerReport:
        run, path, created = self._run(session, case_id, write=True)
        return LedgerReport(str(path), created, run.written, run.read_back, tuple(run.issues))

    def status(self, session: Session, case_id: int) -> LedgerStatus:
        run, path, created = self._run(session, case_id, write=False)
        return LedgerStatus(str(path), not created, run.pending)

    # ------------------------------------------------------------------ #
    # Reconciliation
    # ------------------------------------------------------------------ #

    def _run(self, session: Session, case_id: int, *, write: bool) -> tuple[_Pass, Path, bool]:
        case = self._cases.get_case(session, case_id)
        settings = self._cases.settings(session, case_id)
        path = self._working_path(settings)
        self._keep_original(settings, path)
        created = not path.exists()
        staging: list[Path] = []
        try:
            if created:
                source = self._original(settings)
                if write:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, self._temporary(path, staging))
                load_from = staging[0] if write else source
                stamp = None
            else:
                load_from = path
                stamp = path.stat().st_mtime_ns
            _check_package(load_from)
            try:
                book = load_workbook(load_from)
            except (OSError, KeyError, ValueError, InvalidFileException, zipfile.BadZipFile) as exc:
                raise (LedgerTemplateError if created else LedgerSheetError)(str(path)) from exc
            if created and any(name in book.sheetnames for name in CATALOG_SHEETS):
                raise LedgerTemplateError(str(source))
            if not created and not self._is_working_copy(book):
                raise LedgerSheetError(str(path))
            run = _Pass()
            edited = self._reconcile(session, case_id, case.folder_name, settings, book, run, write)
            if write and (created or run.changed_book):
                self._save(book, path, staging[0] if staging else self._temporary(path, staging), stamp)
            if write:
                self._db.execute("COMMIT")
                if edited is not None:
                    self._import_settings(session, case_id, *edited, run)
            return run, path, created
        except PermissionError as exc:
            raise LedgerLockedError(str(path)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise StorageError(str(exc)) from exc
        finally:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            for made in staging:
                made.unlink(missing_ok=True)

    @staticmethod
    def _working_path(settings: CaseSettings) -> Path:
        text = settings.working_ledger_path.strip()
        if not text:
            raise LedgerNotConfiguredError("working_ledger_path")
        path = Path(text)
        return path if path.suffix.lower() == ".xlsx" else path / LEDGER_FILENAME

    @staticmethod
    def _keep_original(settings: CaseSettings, working: Path) -> None:
        """Refuse a working path that is the original file under any name."""
        text = settings.original_ledger_path.strip()
        if not text:
            return
        source = Path(text)
        try:
            same = source.resolve() == working.resolve() or (
                source.exists() and working.exists() and os.path.samefile(source, working)
            )
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        if same:
            raise LedgerTemplateError(text)

    @staticmethod
    def _is_working_copy(book) -> bool:
        """Only a workbook an earlier sync made carries the case marker."""
        if "Settings" not in book.sheetnames:
            return False
        return any(_canon(row[0]) == _CASE_KEY for row in book["Settings"].iter_rows(max_col=1, values_only=True))

    @staticmethod
    def _original(settings: CaseSettings) -> Path:
        text = settings.original_ledger_path.strip()
        if not text:
            raise LedgerNotConfiguredError("original_ledger_path")
        source = Path(text)
        if not source.is_file():
            raise LedgerTemplateError(text)
        return source

    @staticmethod
    def _temporary(path: Path, made: list[Path]) -> Path:
        """A new file beside ``path`` under a name nothing else has, noted in
        ``made`` so this call removes it and never anything it did not create."""
        handle, name = tempfile.mkstemp(dir=path.parent, prefix=".ledger-", suffix=".xlsx")
        os.close(handle)
        made.append(Path(name))
        return made[-1]

    @staticmethod
    def _save(book, path: Path, staging: Path, stamp: int | None) -> None:
        if path.with_name("~$" + path.name).exists():
            raise LedgerLockedError(str(path))
        book.save(staging)
        if stamp is not None:
            shutil.copymode(path, staging)
        if stamp is not None and path.stat().st_mtime_ns != stamp:
            raise LedgerLockedError(str(path))
        if stamp is None and path.exists():
            raise LedgerLockedError(str(path))
        os.replace(staging, path)

    def _reconcile(self, session, case_id, case_name, settings, book, run: _Pass, write: bool):
        """Leaves the transaction open; the caller commits or rolls back.
        Returns the settings the workbook changes, to be stored only once
        everything else has succeeded."""
        edited = self._settings_rows(case_id, case_name, settings, book, run)
        self._db.execute("BEGIN IMMEDIATE")
        pending = edited[1] if edited else {}
        stored = edited[0] if edited and write else settings
        self._finish_settings(case_id, case_name, stored, book, run, pending)
        for sheet_name, table in _TABLES:
            self._table(case_id, sheet_name, table, book, run)
        if "Excerpt_Map" not in book.sheetnames:
            book.create_sheet("Excerpt_Map").append(list(_EXCERPT_HEADER))
            run.changed_book = True
        return edited

    def _import_settings(self, session, case_id, settings: CaseSettings, changes: dict, run: _Pass) -> None:
        """Store the workbook's settings, then remember them. Until both are
        done the next sync reads them from the workbook again."""
        try:
            self._cases.update_settings(session, case_id, settings)
        except InvalidSettingsError:
            run.issue("Settings", "thresholds", LedgerIssueCode.INVALID)
            run.read_back -= len(changes)
            return
        self._db.execute("BEGIN IMMEDIATE")
        for name, value in changes.items():
            self._remember(case_id, "Settings", name, [value])
        self._db.execute("COMMIT")

    # -- Settings ------------------------------------------------------- #

    def _sheet(self, book, name: str, header: list[str], run: _Pass):
        """The catalog sheet and ``{column name: column number}``."""
        if name not in book.sheetnames:
            book.create_sheet(name).append(header)
            run.changed_book = True
        sheet = book[name]
        columns = {str(c.value): c.column for c in sheet[1] if c.value is not None}
        if any(h not in columns for h in header):
            raise LedgerSheetError(name)
        return sheet, columns

    def _settings_cells(self, book, run: _Pass):
        sheet, columns = self._sheet(book, "Settings", ["name", "value"], run)
        cells = {}
        for row in range(2, sheet.max_row + 1):
            name = _canon(sheet.cell(row, columns["name"]).value)
            if name:
                cells[name] = (row, sheet.cell(row, columns["value"]).value)
        return sheet, columns, cells

    def _digests(self, case_id: int, sheet: str) -> dict[str, str]:
        return dict(self._db.execute(
            "SELECT row_id, digest FROM ledger_sync WHERE case_id = ? AND sheet = ?", (case_id, sheet)
        ).fetchall())

    def _remember(self, case_id: int, sheet: str, row_id: object, values: list) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO ledger_sync (case_id, sheet, row_id, digest) VALUES (?, ?, ?, ?)",
            (case_id, sheet, str(row_id), _digest(values)),
        )

    def _settings_rows(self, case_id, case_name, settings, book, run: _Pass):
        """The settings the workbook changes, or ``None``."""
        _, _, cells = self._settings_cells(book, run)
        if _CASE_KEY in cells and _canon(cells[_CASE_KEY][1]) != case_name:
            raise LedgerSheetError("Settings")
        seen = self._digests(case_id, "Settings")
        changes = {}
        for field in dataclasses.fields(CaseSettings):
            if field.name in _LOCAL_SETTINGS or field.name not in cells:
                continue
            text = _canon(cells[field.name][1])
            current = getattr(settings, field.name)
            if text == _canon(current) or seen.get(field.name) == _digest([text]):
                continue
            try:
                changes[field.name] = type(current)(text)
            except ValueError:
                run.issue("Settings", field.name, LedgerIssueCode.INVALID)
                continue
            run.read_back += 1
            run.pending += 1
            if seen.get(field.name) != _digest([current]):
                run.issue("Settings", field.name, LedgerIssueCode.CONFLICT)
        return (dataclasses.replace(settings, **changes), changes) if changes else None

    def _finish_settings(self, case_id, case_name, stored: CaseSettings, book, run: _Pass, pending: dict) -> None:
        sheet, columns, cells = self._settings_cells(book, run)
        seen = self._digests(case_id, "Settings")
        invalid = {i.record_id for i in run.issues if i.sheet == "Settings" and i.code is LedgerIssueCode.INVALID}
        wanted = {_CASE_KEY: case_name}
        wanted.update({
            f.name: getattr(stored, f.name) for f in dataclasses.fields(CaseSettings) if f.name not in _LOCAL_SETTINGS
        })
        for name, value in wanted.items():
            if name in invalid or name in pending:
                continue
            row, old = cells.get(name, (None, None))
            if row is None:
                row = sheet.max_row + 1
                _put(sheet, row, columns["name"], name)
            elif _canon(old) == _canon(value):
                self._remember(case_id, "Settings", name, [value])
                continue
            elif seen.get(name) != _digest([old]):
                continue  # the workbook wins; it was not applied (read-only check)
            _put(sheet, row, columns["value"], value)
            run.changed_book = True
            run.written += 1
            run.pending += 1
            self._remember(case_id, "Settings", name, [value])

    # -- Tables --------------------------------------------------------- #

    def _table(self, case_id: int, sheet_name: str, table: str, book, run: _Pass) -> None:
        info = [r for r in self._db.execute(f"PRAGMA table_info({table})") if r[1] != "case_id"]
        names = [r[1] for r in info]
        kinds = {r[1]: (r[2].upper(), bool(r[3])) for r in info}
        sheet, columns = self._sheet(book, sheet_name, names, run)
        stored = {
            r[0]: list(r)
            for r in self._db.execute(f"SELECT {', '.join(names)} FROM {table} WHERE case_id = ? ORDER BY id", (case_id,))
        }
        seen = self._digests(case_id, sheet_name)
        if table in _LOGICAL_KEYS:
            self._yield_to_workbook(table, case_id, sheet, columns, names, stored, seen, run)
        matched: set[int] = set()
        last = 1
        for row in range(2, sheet.max_row + 1):
            cells = [sheet.cell(row, columns[n]).value for n in names]
            if all(v is None for v in cells):
                continue
            last = row
            record = cells[names.index("id")]
            text = _canon(record)
            if not text.isdigit() or int(text) in matched:
                run.issue(sheet_name, text or f"row {row}", LedgerIssueCode.INVALID)
                continue
            key = int(text)
            matched.add(key)
            current = stored.get(key)
            if current is not None and _digest(current) == _digest(cells):
                self._remember(case_id, sheet_name, key, current)
                continue
            run.pending += 1
            app_changed_only = current is not None and seen.get(str(key)) == _digest(cells)
            if current is not None and (app_changed_only or sheet_name in _APP_OWNED):
                if not app_changed_only:
                    run.issue(sheet_name, key, LedgerIssueCode.RESTORED)
                self._write_row(case_id, sheet_name, sheet, columns, row, names, current, run)
                continue
            conflict = current is not None and seen.get(str(key)) != _digest(current)
            if not self._apply(case_id, sheet_name, table, names, kinds, key, cells, current):
                run.issue(sheet_name, key, LedgerIssueCode.INVALID)
                continue
            if conflict:
                run.issue(sheet_name, key, LedgerIssueCode.CONFLICT)
            run.read_back += 1
            self._remember(case_id, sheet_name, key, cells)
        for key, current in stored.items():
            if key in matched:
                continue
            run.pending += 1
            if str(key) in seen:
                run.issue(sheet_name, key, LedgerIssueCode.RESTORED)
            last += 1
            self._write_row(case_id, sheet_name, sheet, columns, last, names, current, run)

    def _yield_to_workbook(self, table, case_id, sheet, columns, names, stored: dict, seen: dict, run: _Pass) -> None:
        """Never-synced rows of a rebuilt cache must not block the workbook's own
        rows for the same key or id; rows the workbook lacks are kept under a
        new id."""
        first, second = _LOGICAL_KEYS[table]
        ids, keys = {}, set()
        for row in range(2, sheet.max_row + 1):
            record = _canon(sheet.cell(row, columns["id"]).value)
            key = (_canon(sheet.cell(row, columns[first]).value), _canon(sheet.cell(row, columns[second]).value))
            if record.isdigit():
                ids[int(record)] = key
                keys.add(key)
        field, value = names.index(first), names.index(second)
        displaced = []
        for number, current in list(stored.items()):
            key = (_canon(current[field]), _canon(current[value]))
            if str(number) in seen or (number not in ids and key not in keys):
                continue
            self._db.execute(f"DELETE FROM {table} WHERE id = ? AND case_id = ?", (number, case_id))
            del stored[number]
            run.pending += 1
            if key not in keys:
                displaced.append(current)
        if not displaced:
            return
        highest = max([*ids, *stored])
        others = [n for n in names if n != "id"]
        holes = ", ".join("?" * (len(others) + 2))
        for number, current in enumerate(displaced, highest + 1):
            values = [v for n, v in zip(names, current) if n != "id"]
            self._db.execute(
                f"INSERT INTO {table} (case_id, id, {', '.join(others)}) VALUES ({holes})",
                (case_id, number, *values),
            )
            stored[number] = [number if n == "id" else v for n, v in zip(names, current)]

    def _write_row(self, case_id, sheet_name, sheet, columns, row, names, values, run: _Pass) -> None:
        if not all(_writable(v) for v in values):
            run.issue(sheet_name, values[names.index("id")], LedgerIssueCode.INVALID)
            return
        for name, value in zip(names, values):
            _put(sheet, row, columns[name], value)
        run.written += 1
        run.changed_book = True
        self._remember(case_id, sheet_name, values[names.index("id")], values)

    def _apply(self, case_id, sheet_name, table, names, kinds, key, cells, current) -> bool:
        """Take a workbook row into the cache; ``False`` leaves the cache as it was."""
        try:
            values = []
            for name, cell in zip(names, cells):
                kind, not_null = kinds[name]
                text = _canon(cell)
                if text == "":
                    if not_null and kind != "TEXT":
                        return False
                    values.append("" if not_null else None)
                elif kind == "INTEGER":
                    values.append(int(text))
                elif kind == "REAL":
                    values.append(float(text))
                else:
                    values.append(text)
        except ValueError:
            return False
        self._db.execute("SAVEPOINT ledger_row")
        try:
            if current is None:
                holes = ", ".join("?" * (len(names) + 1))
                self._db.execute(f"INSERT INTO {table} (case_id, {', '.join(names)}) VALUES ({holes})", (case_id, *values))
            else:
                sets = ", ".join(f"{n} = ?" for n in names)
                self._db.execute(f"UPDATE {table} SET {sets} WHERE id = ? AND case_id = ?", (*values, key, case_id))
            self._validate(case_id, table, key, None if current is None else dict(zip(names, current)))
            if table == "catalog_inventory" and current is not None:
                for name, old, new in zip(names, current, values):
                    if _canon(old) != _canon(new):
                        insert_decision(
                            self._db, case_id, f"D{key:06d}", LogAction.RECLASSIFY, f"{name}={_canon(old)}",
                            f"{name}={_canon(new)}", "", "workbook", commit=False,
                        )
        except (sqlite3.IntegrityError, ValueError, KeyError, TypeError, AttributeError, StorageError):
            self._db.execute("ROLLBACK TO ledger_row")
            self._db.execute("RELEASE ledger_row")
            return False
        self._db.execute("RELEASE ledger_row")
        return True

    def _validate(self, case_id: int, table: str, key: int, previous: dict | None) -> None:
        """Raise if the application could not read this row back, or an edit
        assigns a category value the vocabulary does not allow. ``previous`` is
        the cached row being edited, ``None`` when the row is being restored."""
        def row(columns: str) -> tuple:
            return self._db.execute(f"SELECT {columns} FROM {table} WHERE id = ?", (key,)).fetchone()

        def require(parent: str, prefix: str, reference: str) -> None:
            number = parse_id(reference, prefix)
            if number is None or not self._db.execute(
                f"SELECT 1 FROM {parent} WHERE id = ? AND case_id = ?", (number, case_id)
            ).fetchone():
                raise ValueError(reference)

        if table == "intake_batches":
            ProductionFileIntake._batch_from_row(row(_BATCH_COLUMNS))
        elif table == "intake_files":
            record = ProductionFileIntake._record(row(_FILE_COLUMNS))
            require("intake_batches", "B", record.batch_id)
        elif table == "catalog_vocabulary":
            ProductionVocabulary._entry(row(_VOCABULARY_COLUMNS))
        elif table == "catalog_proposals":
            proposal = _row_to_proposal(row(_PROPOSAL_COLUMNS))
            require("intake_files", "F", proposal.file_id)
            require("catalog_runs", "R", proposal.run_id)
        elif table == "catalog_decision_log":
            _row_to_log(row(_LOG_COLUMNS))
        elif table == "catalog_rules":
            _row_to_rule(row(_RULE_COLUMNS))
        elif table == "catalog_runs":
            run = ProductionClassifier._from_row(row(_RUN_COLUMNS))
            datetime.fromisoformat(run.started_at)
            if run.finished_at:
                datetime.fromisoformat(run.finished_at)
            paused = run.status is RunStatus.PAUSED
            if not 0 <= run.cursor <= len(run.file_ids) or (paused and run.paused_at not in run.file_ids):
                raise ValueError(f"cursor={run.cursor}")
            for file_id in [*run.file_ids, *run.skipped, *([run.paused_at] if run.paused_at else [])]:
                require("intake_files", "F", file_id)
        elif table == "catalog_inventory":
            doc = _row_to_doc(row(_DOC_COLUMNS))
            if doc.status not in DOC_STATUSES:
                raise ValueError(f"status={doc.status}")
            require("intake_files", "F", doc.parent_file_id)
            require("catalog_proposals", "P", doc.promoted_from_proposal_id)
            for name, parent in (("parent_doc_id", doc.parent_doc_id), ("excerpt_of_doc_id", doc.excerpt_of_doc_id)):
                # only an edit can point nowhere; a rebuild may restore the child first
                if parent and previous and previous[name] != parent:
                    require("catalog_inventory", "D", parent)
            checks = [("doc_type", doc.doc_type, previous and previous["doc_type"] == doc.doc_type),
                      ("document_family", doc.document_family,
                       previous and previous["document_family"] == doc.document_family),
                      ("custodian", doc.custodian, previous and previous["custodian"] == doc.custodian)]
            old_tags = json.loads(previous["issue_tags"] or "[]") if previous else []
            checks += [("issue_tag", tag, tag in old_tags) for tag in doc.issue_tags]
            for field, value, kept in checks:
                known = dict(self._db.execute(
                    "SELECT value, deprecated FROM catalog_vocabulary WHERE case_id = ? AND field_name = ?",
                    (case_id, field),
                ).fetchall())
                if not value or not known:
                    continue
                # deprecated values stay readable where they already are; they cannot be newly assigned
                historical = previous is None or kept
                if value not in known or (known[value] and not historical):
                    raise ValueError(f"{field}={value}")
