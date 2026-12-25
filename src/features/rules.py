"""SQLite-backed implementation of ``contracts.RuleLibrary`` (layer 3).

Ported from ``pro-se-litigation-engine/app/registry.py`` (``build_rule``,
``compile_term``) and the dry-run in ``app/classifier.py``. Where the
original kept one ``<rule_id>.v<n>.yaml`` per version, this keeps one row
per version in the shared database: a version is never overwritten and a
rule is never deleted, so the lifecycle guarantees of SCANNER section 11
hold unchanged. Authoring always produces a ``DRAFT``; activation and
retirement are explicit, logged steps.

Validation (design section 5.5) runs in ``catalog_engine.validate_rule``
against the live registry, the case's vocabulary and the case's template
variables, so a rule that fails to resolve today is rejected today.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

import yaml

from contracts import (
    MAX_REQUIRED_TERMS,
    MIN_REQUIRED_TERMS,
    CaseRegistry,
    DocType,
    DocTypeRegistry,
    DryRunMatch,
    DryRunReport,
    FileIntake,
    InvalidRuleError,
    LogAction,
    OcrQualityStatus,
    Phase2Status,
    RegistryLoadError,
    Rule,
    RuleDefinition,
    RuleLibrary,
    RuleStateError,
    RuleStatus,
    Session,
    StorageError,
    UnknownDocTypeError,
    UnknownRuleError,
    UserAuthenticator,
    Vocabulary,
)
from src.features.catalog_engine import (
    CATALOG_SCHEMA,
    AllowedCheck,
    _CompiledRule,
    allowed_check,
    default_extractors_of,
    dump_definition,
    dump_json,
    evaluate,
    extract,
    insert_decision,
    load_definition,
    normalize_pages,
    now,
    read_pages,
    validate_rule,
)

_OCR_PROBLEM = (OcrQualityStatus.EMPTY_TEXT, OcrQualityStatus.OCR_ERROR)
_COLUMNS = (
    "rule_id, version, status, definition_json, created_at, created_by, modified_at, modified_by,"
    " retired_at, retired_reason"
)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _row_to_rule(row: tuple) -> Rule:
    rule_id, version, status, definition, created_at, created_by, modified_at, modified_by, retired_at, reason = row
    return Rule(
        definition=load_definition(definition),
        version=int(version),
        status=RuleStatus(status),
        created_at=datetime.fromisoformat(created_at),
        created_by=created_by,
        modified_at=_dt(modified_at),
        modified_by=modified_by,
        retired_at=_dt(retired_at),
        retired_reason=reason,
    )

#: A rule id names a file: no separators or characters Windows refuses.
_RULE_ID = re.compile(r'[^<>:"/\\|?*\x00-\x1f]*[^<>:"/\\|?*\x00-\x1f. ]')
_STAMPS = ("created_at", "modified_at", "retired_at")


def _rule_yaml(rule: Rule) -> str:
    definition = json.loads(dump_definition(rule.definition))
    for name in ("fields", "extractors"):
        definition[name] = dict(definition[name])
    record = {
        "rule_id": rule.rule_id,
        "version": rule.version,
        "status": rule.status.value,
        **definition,
        "created_at": rule.created_at.isoformat(),
        "created_by": rule.created_by,
        "modified_at": rule.modified_at.isoformat() if rule.modified_at else None,
        "modified_by": rule.modified_by,
        "retired_at": rule.retired_at.isoformat() if rule.retired_at else None,
        "retired_reason": rule.retired_reason,
    }
    return yaml.safe_dump(record, sort_keys=False, allow_unicode=True)


def _read_rule_file(path: Path) -> tuple:
    """The file as a ``_COLUMNS`` row. Only rule_id, version, status, doc_type
    and the terms must be written by a human."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        stamps = {}
        for name in _STAMPS:
            value = data.get(name)
            if value is not None:
                value = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
                value = (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()
            stamps[name] = value
        for name in ("fields", "extractors"):
            data[name] = [[str(k), str(v)] for k, v in (data.get(name) or {}).items()]
        definition = load_definition(dump_json(data))
        version = int(data["version"])
        if path.name != f"{definition.rule_id}.v{version}.yaml":
            raise ValueError("file name does not match rule_id and version")
        created = stamps["created_at"] or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
        return (
            definition.rule_id, version, RuleStatus(data["status"]).value, dump_definition(definition), created,
            str(data.get("created_by") or ""), stamps["modified_at"], str(data.get("modified_by") or ""),
            stamps["retired_at"], str(data.get("retired_reason") or ""),
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError) as exc:
        raise StorageError(f"rule file {path.name}: {exc}") from exc


def _write_file(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=".rule-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    except OSError as exc:
        raise StorageError(str(exc)) from exc


class ProductionRuleLibrary(RuleLibrary):
    """Versioned rules per case, stored as YAML files and indexed in SQLite.

    Args:
        db_path: Database file shared with the other production features.
        authenticator: Kept for parity; sessions are validated through ``cases``.
        cases: Resolves the case and supplies the template variables.
        intake: Resolves the files a dry-run reads.
        registry: The doc-type registry rules bind to.
        vocabulary: The case vocabulary anchor classes and overrides are checked against.
        rules_dir: Root of the per-case YAML folders; by default
            ``<database name>-rules`` beside the database.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        vocabulary: Vocabulary,
        rules_dir: str | Path | None = None,
    ) -> None:
        self._auth = authenticator
        database = Path(db_path)
        self._rules_dir = Path(rules_dir) if rules_dir else database.with_name(f"{database.stem}-rules")
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._vocabulary = vocabulary
        self._click_ready: set[tuple[int, str, int]] = set()
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.executescript(CATALOG_SCHEMA)
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS catalog_click_authoring ("
                "case_id INTEGER NOT NULL, rule_id TEXT NOT NULL, version INTEGER NOT NULL,"
                "PRIMARY KEY (case_id, rule_id, version))"
            )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def rules(self, session: Session, case_id: int, status: RuleStatus | None = None) -> list[Rule]:
        self._load(session, case_id)
        rows = self._query(
            f"SELECT {_COLUMNS} FROM catalog_rules WHERE case_id = ? ORDER BY rule_id, version", (case_id,)
        )
        latest: dict[str, Rule] = {}
        for row in rows:
            rule = _row_to_rule(row)
            if status is None or rule.status is status:
                latest[rule.rule_id] = rule  # ascending version order: the last one wins
        return [latest[rule_id] for rule_id in sorted(latest)]

    def get_rule(self, session: Session, case_id: int, rule_id: str) -> Rule:
        return self._versions(session, case_id, rule_id)[-1]

    def history(self, session: Session, case_id: int, rule_id: str) -> list[Rule]:
        return self._versions(session, case_id, rule_id)

    def author(self, session: Session, case_id: int, definition: RuleDefinition, actor: str) -> Rule:
        return self._author(session, case_id, definition, actor)

    def _author_click(
        self, session: Session, case_id: int, definition: RuleDefinition, actor: str, file_id: str
    ) -> Rule:
        return self._author(session, case_id, definition, actor, file_id)

    def _author(
        self, session: Session, case_id: int, definition: RuleDefinition, actor: str, file_id: str | None = None
    ) -> Rule:
        self._load(session, case_id)
        _, problems = self._validate(session, case_id, definition)
        if not _RULE_ID.fullmatch(definition.rule_id) or self._query(
            "SELECT 1 FROM catalog_rules WHERE case_id = ? AND rule_id <> ? AND lower(rule_id) = lower(?)",
            (case_id, definition.rule_id, definition.rule_id),
        ):
            problems = (*problems, f"rule {definition.rule_id}: rule_id is not usable as a file name")
        if problems:
            raise InvalidRuleError(problems)
        try:
            with self._db:
                rows = self._db.execute(
                    "SELECT MAX(version) FROM catalog_rules WHERE case_id = ? AND rule_id = ?",
                    (case_id, definition.rule_id),
                ).fetchall()
                version = int(rows[0][0] or 0) + 1
                created = now()
                self._db.execute(
                    "INSERT INTO catalog_rules (case_id, rule_id, version, status, definition_json, created_at, created_by)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        case_id, definition.rule_id, version, RuleStatus.DRAFT.value, dump_definition(definition),
                        created.isoformat(), actor,
                    ),
                )
                rule = self._version(case_id, definition.rule_id, version)
                action = LogAction.RULE_AUTHORED if version == 1 else LogAction.RULE_MODIFIED
                insert_decision(
                    self._db, case_id, definition.rule_id, action, "", RuleStatus.DRAFT.value, "", actor,
                    definition.rule_id, version, commit=False,
                )
                if file_id is not None:
                    self._register_click_version(case_id, definition.rule_id, version)
                    self._record_click_authored(session, case_id, file_id, rule, actor)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        self._export(session, case_id, definition.rule_id)
        return rule

    def dry_run(
        self, session: Session, case_id: int, rule_id: str, file_ids: Sequence[str] | None = None
    ) -> DryRunReport:
        rule = self.get_rule(session, case_id, rule_id)
        compiled, problems = self._validate(session, case_id, rule.definition)
        if compiled is None:
            raise InvalidRuleError(problems)
        if file_ids is None:
            records = [
                r
                for r in self._intake.files(session, case_id, limit=1_000_000)
                if r.phase2_status is Phase2Status.QUEUED
            ]
        else:
            records = [self._intake.get_file(session, case_id, fid) for fid in file_ids]
        others = [
            other
            for other in (self._validate(session, case_id, r.definition)[0] for r in self.rules(session, case_id, RuleStatus.ACTIVE))
            if other is not None and other.definition.rule_id != rule_id
        ]
        allowed = self._allowed(session, case_id)
        window = self._cases.settings(session, case_id).first_pages_ocr_window
        matches: list[DryRunMatch] = []
        declared = {name for name, _ in rule.definition.extractors}
        successes = total = 0
        for record in records:
            if record.ocr_quality_status in _OCR_PROBLEM:
                continue
            reading = read_pages(record, window)
            if reading.failed:
                continue
            pages = normalize_pages(reading.raw_pages)
            ev = evaluate(compiled, pages)
            if not ev.matched:
                continue
            extraction = extract(compiled, pages, allowed)
            also = tuple(o.definition.rule_id for o in others if evaluate(o, pages).matched)
            for name, ok in extraction.extractor_success:
                if name in declared:
                    total += 1
                    successes += int(ok)
            matches.append(
                DryRunMatch(
                    file_id=record.file_id,
                    anchors=ev.anchors,
                    already_matched_by=also,
                    extractor_success=extraction.extractor_success,
                    false_positive_risk=record.file_id in rule.definition.known_non_matches or bool(extraction.warnings),
                )
            )
        return DryRunReport(
            rule_id=rule_id,
            version=rule.version,
            files_checked=len(records),
            matches=tuple(matches),
            new_conflicts=sum(1 for m in matches if m.already_matched_by),
            extractor_success_rate=None if not declared else (successes / total if total else 0.0),
        )

    def activate(self, session: Session, case_id: int, rule_id: str, actor: str) -> Rule:
        versions = self._versions(session, case_id, rule_id)
        current = versions[-1]
        if current.status is not RuleStatus.DRAFT:
            raise RuleStateError(rule_id)
        prerequisite = self._query(
            "SELECT 1 FROM catalog_click_authoring WHERE case_id = ? AND rule_id = ? AND version = ?",
            (case_id, rule_id, current.version),
        )
        if prerequisite and (case_id, rule_id, current.version) not in self._click_ready:
            raise RuleStateError(rule_id)
        _, problems = self._validate(session, case_id, current.definition)
        if problems:
            raise InvalidRuleError(problems)
        stamp = now().isoformat()
        try:
            with self._db:
                for old in versions[:-1]:
                    if old.status is RuleStatus.ACTIVE:
                        self._db.execute(
                            "UPDATE catalog_rules SET status = ?, retired_at = ?, retired_reason = ?"
                            " WHERE case_id = ? AND rule_id = ? AND version = ?",
                            (
                                RuleStatus.RETIRED.value, stamp, f"superseded by version {current.version}",
                                case_id, rule_id, old.version,
                            ),
                        )
                self._db.execute(
                    "UPDATE catalog_rules SET status = ?, modified_at = ?, modified_by = ?"
                    " WHERE case_id = ? AND rule_id = ? AND version = ?",
                    (RuleStatus.ACTIVE.value, stamp, actor, case_id, rule_id, current.version),
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        insert_decision(
            self._db, case_id, rule_id, LogAction.RULE_MODIFIED, RuleStatus.DRAFT.value, RuleStatus.ACTIVE.value,
            "", actor, rule_id, current.version,
        )
        self._export(session, case_id, rule_id)
        return self._version(case_id, rule_id, current.version)

    def retire(self, session: Session, case_id: int, rule_id: str, actor: str, reason: str) -> Rule:
        current = self._versions(session, case_id, rule_id)[-1]
        if current.status is not RuleStatus.ACTIVE:
            raise RuleStateError(rule_id)
        self._write(
            "UPDATE catalog_rules SET status = ?, retired_at = ?, retired_reason = ?"
            " WHERE case_id = ? AND rule_id = ? AND version = ?",
            (RuleStatus.RETIRED.value, now().isoformat(), reason, case_id, rule_id, current.version),
        )
        insert_decision(
            self._db, case_id, rule_id, LogAction.RULE_RETIRED, RuleStatus.ACTIVE.value, RuleStatus.RETIRED.value,
            reason, actor, rule_id, current.version,
        )
        self._export(session, case_id, rule_id)
        return self._version(case_id, rule_id, current.version)

    # ------------------------------------------------------------------ #
    # Private: the YAML files
    # ------------------------------------------------------------------ #

    def _folder(self, session: Session, case_id: int) -> Path:
        case = self._cases.get_case(session, case_id)
        return self._rules_dir / (case.case_number or f"workspace-{case.id}")

    def _load(self, session: Session, case_id: int) -> None:
        """Bring the index up to the files. A version with no file (an older
        database, or a rebuild from the workbook, or a deleted file) is written
        out: a rule is never deleted."""
        folder = self._folder(session, case_id)
        files = {}
        for path in sorted(folder.glob("*.yaml")):
            row = _read_rule_file(path)
            files[row[0], row[1]] = row
        indexed = {
            (row[0], row[1]): row
            for row in self._query(f"SELECT {_COLUMNS} FROM catalog_rules WHERE case_id = ?", (case_id,))
        }
        names = [name.strip() for name in _COLUMNS.split(",")]
        for key, row in files.items():
            known = indexed.get(key)
            # definition_json is the only column a version may never change
            if known is not None and known[3] != row[3]:
                raise StorageError(f"rule file {key[0]}.v{key[1]}.yaml: a stored version was edited; add a new one")
            if known is None and indexed and row[2] != RuleStatus.DRAFT.value:
                raise StorageError(f"rule file {key[0]}.v{key[1]}.yaml: a new version must be a draft")
        try:
            with self._db:  # all or nothing: a rebuild must not stop half way
                for key, row in files.items():
                    if key not in indexed:
                        self._db.execute(
                            f"INSERT INTO catalog_rules (case_id, {_COLUMNS})"
                            f" VALUES ({', '.join('?' * (len(names) + 1))})",
                            (case_id, *row),
                        )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        # the application sets the lifecycle: a file that disagrees is written back
        for key, row in indexed.items():
            if files.get(key) != row:
                _write_file(folder / f"{key[0]}.v{key[1]}.yaml", _rule_yaml(_row_to_rule(row)))

    def _export(self, session: Session, case_id: int, rule_id: str) -> None:
        folder = self._folder(session, case_id)
        for row in self._query(
            f"SELECT {_COLUMNS} FROM catalog_rules WHERE case_id = ? AND rule_id = ?", (case_id, rule_id)
        ):
            _write_file(folder / f"{row[0]}.v{row[1]}.yaml", _rule_yaml(_row_to_rule(row)))

    # ------------------------------------------------------------------ #
    # Private: validation
    # ------------------------------------------------------------------ #

    def _register_click_version(self, case_id: int, rule_id: str, version: int) -> None:
        self._db.execute(
            "INSERT INTO catalog_click_authoring (case_id, rule_id, version) VALUES (?, ?, ?)",
            (case_id, rule_id, version),
        )

    def _set_click_ready(self, case_id: int, rule_id: str, version: int, ready: bool) -> None:
        key = case_id, rule_id, version
        if ready:
            self._click_ready.add(key)
        else:
            self._click_ready.discard(key)

    def _record_click_authored(self, session: Session, case_id: int, file_id: str, rule: Rule, actor: str) -> None:
        self._auth.current_user(session)
        insert_decision(
            self._db, case_id, file_id, LogAction.RULE_AUTHORED_CLICK, "", RuleStatus.DRAFT.value,
            "", actor, rule.rule_id, rule.version, commit=False,
        )

    def _allowed(self, session: Session, case_id: int) -> AllowedCheck:
        values: dict[str, set[str]] = {}
        for entry in self._vocabulary.entries(session, case_id):
            if not entry.deprecated:
                values.setdefault(entry.field_name, set()).add(entry.value)
        return allowed_check(values)

    def _validate(self, session: Session, case_id: int, definition: RuleDefinition) -> tuple[_CompiledRule | None, tuple[str, ...]]:
        """Compile against the live registry, vocabulary and settings."""
        doc_type: DocType | None
        try:
            doc_type = self._registry.get(session, definition.doc_type)
        except UnknownDocTypeError:
            doc_type = None
        except RegistryLoadError as exc:
            return None, tuple(f"rule {definition.rule_id}: registry: {p}" for p in exc.problems)
        defaults = default_extractors_of(self._registry, definition.doc_type)
        variables = self._cases.settings(session, case_id).template_variables()
        return validate_rule(
            definition, doc_type, defaults, variables, self._allowed(session, case_id), MIN_REQUIRED_TERMS, MAX_REQUIRED_TERMS
        )

    # ------------------------------------------------------------------ #
    # Private: storage
    # ------------------------------------------------------------------ #

    def _versions(self, session: Session, case_id: int, rule_id: str) -> list[Rule]:
        self._load(session, case_id)
        rows = self._query(
            f"SELECT {_COLUMNS} FROM catalog_rules WHERE case_id = ? AND rule_id = ? ORDER BY version",
            (case_id, rule_id),
        )
        if not rows:
            raise UnknownRuleError(rule_id)
        return [_row_to_rule(row) for row in rows]

    def _version(self, case_id: int, rule_id: str, version: int) -> Rule:
        rows = self._query(
            f"SELECT {_COLUMNS} FROM catalog_rules WHERE case_id = ? AND rule_id = ? AND version = ?",
            (case_id, rule_id, version),
        )
        return _row_to_rule(rows[0])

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
