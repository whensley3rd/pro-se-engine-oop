"""SQLite-backed implementation of ``contracts.Classifier`` (Phase 3).

Ported from ``pro-se-litigation-engine/app/classifier.py`` and
``app/matching.py``, including the resume fix in commit ``e29e3a6``: the
file a run was aborted at is recorded with an "aborted at" row, and a
resume re-queues that file and pauses on it again; the new row notes that
it supersedes the abort row.

What this class does not do, by construction:

* It never classifies without exactly one matching, human-authored,
  ``ACTIVE`` rule. Zero is ``UNKNOWN``, several is ``CONFLICT``, one with an
  unfilled required field is ``INCOMPLETE``, and a file the OCR gate
  rejected (or that cannot be read now) is ``OCR_PROBLEM``.
* It never reads a filename or folder path to classify; the original name
  reaches the pause payload for the human's reference only.
* It never authors or edits a rule, a registry entry or a vocabulary value.
* It never writes the inventory. It appends proposals and decision-log rows.
* It never continues past ``UNKNOWN``, ``INCOMPLETE``, ``OCR_PROBLEM`` or a
  high-risk ``CONFLICT`` on its own.

The run's progress (file list, cursor, skipped files) lives in the
database, so an aborted run survives a restart. The outcome of the file a
run is paused on is kept in memory and recomputed from the file when it is
not there (after a restart), since classification is deterministic.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Sequence

from contracts import (
    MAX_REQUIRED_TERMS,
    MIN_REQUIRED_TERMS,
    UNKNOWN_PENDING_REVIEW,
    CaseRegistry,
    CaseSettings,
    Classifier,
    ClassifierRun,
    DocType,
    DocTypeRegistry,
    FileIntake,
    FileRecord,
    LogAction,
    MatchStatus,
    MissingTemplateVariablesError,
    OcrQualityStatus,
    PausePayload,
    PauseReason,
    Phase2Status,
    PrivilegeClass,
    RegistryLoadError,
    Resolution,
    ReviewStatus,
    Rule,
    RuleDiagnostic,
    RuleLibrary,
    RuleStatus,
    RunStartError,
    RunStateError,
    RunStatus,
    Session,
    StepResult,
    StorageError,
    TextHint,
    UnknownRunError,
    UserAuthenticator,
    Vocabulary,
)
from src.features.catalog_engine import (
    CATALOG_SCHEMA,
    AllowedCheck,
    _CompiledRule,
    _Evaluation,
    _Extraction,
    _Reading,
    allowed_check,
    default_extractors_of,
    combined_pdf_markers,
    dump_anchors,
    dump_json,
    evaluate,
    extract,
    format_id,
    insert_decision,
    load_strings,
    normalize_pages,
    now,
    parse_date,
    parse_id,
    read_pages,
    unknown_doc_type,
    validate_rule,
)

_ACTOR = "classifier"
_OCR_PROBLEM = (OcrQualityStatus.EMPTY_TEXT, OcrQualityStatus.OCR_ERROR)
#: Warning text on the row recorded for the file a run was aborted at. That
#: file was never resolved, so a resume must pause on it again.
ABORTED_AT_NOTE = "run aborted by owner at file"
_SKIP_NOTE = "owner chose to skip (SCANNER_OPERATING_RULES section 4(d))"
_RUN_COLUMNS = "id, case_id, started_at, finished_at, status, cursor, file_ids_json, skipped_json, paused_at_file_id"


def _run_id(row_id: int) -> str:
    return format_id("R", row_id, 4)


@dataclasses.dataclass(frozen=True)
class _Loaded:
    """What the start checklist produced: settings, the compiled active
    rules, the registry and a vocabulary snapshot."""

    settings: CaseSettings
    active: tuple[tuple[Rule, _CompiledRule], ...]
    types: dict[str, DocType]
    allowed: AllowedCheck

    @property
    def unknown(self) -> DocType:
        return self.types.get(UNKNOWN_PENDING_REVIEW) or unknown_doc_type()


@dataclasses.dataclass(frozen=True)
class _Outcome:
    """Applying the active rules to one file. ``reason`` is set exactly when
    the classifier must pause."""

    status: MatchStatus
    reason: PauseReason | None
    doc_type: DocType
    rule: Rule | None
    evaluation: _Evaluation | None
    extraction: _Extraction | None
    conflicting: tuple[str, ...]
    missing_fields: tuple[str, ...]
    diagnostics: tuple[RuleDiagnostic, ...]
    hints: tuple[TextHint, ...]
    reading: _Reading
    ocr_status: OcrQualityStatus
    combined: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclasses.dataclass
class _RunRow:
    id: int
    case_id: int
    started_at: str
    finished_at: str | None
    status: RunStatus
    cursor: int
    file_ids: list[str]
    skipped: list[str]
    paused_at: str | None

    @property
    def run_id(self) -> str:
        return _run_id(self.id)


@dataclasses.dataclass(frozen=True)
class _Paused:
    record: FileRecord
    outcome: _Outcome
    active_count: int


class ProductionClassifier(Classifier):
    """Drives one run at a time per case on top of SQLite.

    Args:
        db_path: Database file shared with the other production features.
        authenticator: Validates sessions on the run-id methods.
        cases: Resolves the case and supplies settings and template variables.
        intake: The file inventory the queue is built from and read through.
        registry: The doc-type registry (re-read on every checklist).
        rules: The rule library; only its ``ACTIVE`` rules classify.
        vocabulary: Read once per checklist to validate extracted category values.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        rules: RuleLibrary,
        vocabulary: Vocabulary,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._rules = rules
        self._vocabulary = vocabulary
        self._paused: dict[int, _Paused] = {}
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.executescript(CATALOG_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def pause(self, session: Session, run_id: str) -> PausePayload:
        row = self._find(session, run_id)
        if row.status is not RunStatus.PAUSED or row.cursor >= len(row.file_ids):
            raise RunStateError(run_id)
        paused = self._current_pause(session, row)
        return self._payload(row, paused.record, paused.outcome, paused.active_count)

    def start(self, session: Session, case_id: int, file_ids: Sequence[str] | None = None) -> ClassifierRun:
        self._cases.get_case(session, case_id)
        self._checklist(session, case_id)
        if file_ids is None:
            ids = [
                r.file_id
                for r in self._intake.files(session, case_id, limit=1_000_000)
                if r.phase2_status in (Phase2Status.QUEUED, Phase2Status.OCR_PROBLEM)
            ]
        else:
            ids = [self._intake.get_file(session, case_id, fid).file_id for fid in file_ids]
        row_id = self._write(
            "INSERT INTO catalog_runs (case_id, started_at, status, cursor, file_ids_json, skipped_json)"
            " VALUES (?, ?, ?, 0, ?, '[]')",
            (case_id, now().isoformat(), RunStatus.RUNNING.value, dump_json(ids)),
        )
        return self._to_run(self._row(row_id))

    def step(self, session: Session, run_id: str) -> StepResult:
        row = self._find(session, run_id)
        if row.status is not RunStatus.RUNNING:
            raise RunStateError(run_id)
        return self._advance(session, row, self._checklist(session, row.case_id))

    def pending_pause(self, session: Session, run_id: str) -> PausePayload:
        row = self._find(session, run_id)
        if row.status is not RunStatus.PAUSED or row.cursor >= len(row.file_ids):
            raise RunStateError(run_id)
        paused = self._current_pause(session, row)
        return self._payload(row, paused.record, paused.outcome, paused.active_count)

    def resolve(self, session: Session, run_id: str, resolution: Resolution) -> StepResult:
        row = self._find(session, run_id)
        if row.status is not RunStatus.PAUSED or row.cursor >= len(row.file_ids):
            raise RunStateError(run_id)
        if resolution is Resolution.RELOAD:
            return self._reload(session, row)
        paused = self._current_pause(session, row)
        record, outcome = paused.record, paused.outcome
        if resolution is Resolution.ABORT:
            if outcome.status is not MatchStatus.OCR_PROBLEM:
                self._write_proposal(
                    row, record, outcome, (f"{ABORTED_AT_NOTE} {row.cursor + 1} of {len(row.file_ids)}",)
                )
            self._paused.pop(row.id, None)
            row.status, row.finished_at = RunStatus.ABORTED, now().isoformat()
            self._save(row)
            return StepResult(self._to_run(row), None)
        # SKIP: record the file as unknown_pending_review (OCR problems keep their row) and go on.
        if outcome.status is not MatchStatus.OCR_PROBLEM:
            self._write_proposal(row, record, outcome, (_SKIP_NOTE,))
            insert_decision(
                self._db, row.case_id, record.file_id, LogAction.CLASSIFY, "", UNKNOWN_PENDING_REVIEW, _SKIP_NOTE, _ACTOR
            )
            row.skipped.append(record.file_id)
        self._paused.pop(row.id, None)
        row.cursor += 1
        row.status, row.paused_at = RunStatus.RUNNING, None
        self._save(row)
        return self._advance(session, row, self._checklist(session, row.case_id))

    def resume(self, session: Session, run_id: str) -> StepResult:
        row = self._find(session, run_id)
        if row.status is not RunStatus.ABORTED:
            raise RunStateError(run_id)
        loaded = self._checklist(session, row.case_id)
        row.status, row.finished_at, row.paused_at = RunStatus.RUNNING, None, None
        self._save(row)
        return self._advance(session, row, loaded)

    def runs(self, session: Session, case_id: int) -> list[ClassifierRun]:
        self._cases.get_case(session, case_id)
        rows = self._query(f"SELECT {_RUN_COLUMNS} FROM catalog_runs WHERE case_id = ? ORDER BY id DESC", (case_id,))
        return [self._to_run(self._from_row(r)) for r in rows]

    # ------------------------------------------------------------------ #
    # Private: the start checklist (SCANNER section 15)
    # ------------------------------------------------------------------ #

    def _checklist(self, session: Session, case_id: int) -> _Loaded:
        """Settings, registry and every active rule must validate, or the
        run does not start (and nothing is read)."""
        settings = self._cases.settings(session, case_id)
        missing = settings.missing_template_variables()
        if missing:
            raise MissingTemplateVariablesError(missing)
        try:
            types = {t.name: t for t in self._registry.doc_types(session)}
        except RegistryLoadError as exc:
            raise RunStartError(exc.problems) from exc
        values: dict[str, set[str]] = {}
        for entry in self._vocabulary.entries(session, case_id):
            if not entry.deprecated:
                values.setdefault(entry.field_name, set()).add(entry.value)
        allowed = allowed_check(values)
        variables = settings.template_variables()
        active: list[tuple[Rule, _CompiledRule]] = []
        problems: list[str] = []
        for rule in self._rules.rules(session, case_id, status=RuleStatus.ACTIVE):
            doc_type = types.get(rule.definition.doc_type)
            extractors = default_extractors_of(self._registry, rule.definition.doc_type) if doc_type else ()
            compiled, found = validate_rule(
                rule.definition, doc_type, extractors, variables, allowed, MIN_REQUIRED_TERMS, MAX_REQUIRED_TERMS
            )
            if compiled is None:
                problems.extend(found)
            else:
                active.append((rule, compiled))
        if problems:
            raise RunStartError(tuple(problems))
        return _Loaded(settings, tuple(active), types, allowed)

    # ------------------------------------------------------------------ #
    # Private: one file (design section 7.3)
    # ------------------------------------------------------------------ #

    def _classify(self, record: FileRecord, loaded: _Loaded) -> _Outcome:
        unknown = loaded.unknown
        reading = read_pages(record, loaded.settings.first_pages_ocr_window)
        pages = normalize_pages(reading.raw_pages)
        combined = combined_pdf_markers(pages)
        ocr_status = OcrQualityStatus.OCR_ERROR if reading.failed else record.ocr_quality_status
        if record.phase2_status is Phase2Status.OCR_PROBLEM or ocr_status in _OCR_PROBLEM:
            return _Outcome(
                MatchStatus.OCR_PROBLEM, PauseReason.OCR_PROBLEM, unknown, None, None, None, (), (), (), (),
                reading, ocr_status, combined, (),
            )
        evaluations = [(rule, evaluate(compiled, pages)) for rule, compiled in loaded.active]
        diagnostics = tuple(
            RuleDiagnostic(rule.rule_id, len(ev.anchors), len(ev.rule.required), ev.missing_terms, ev.forbidden_hit)
            for rule, ev in evaluations
        )
        hints = tuple(
            TextHint(feature=ev.anchors[0].term, doc_types=(rule.definition.doc_type,))
            for rule, ev in evaluations
            if not ev.matched and ev.anchors
        )
        hits = [(rule, ev) for rule, ev in evaluations if ev.matched]
        if not hits:
            return _Outcome(
                MatchStatus.UNKNOWN, PauseReason.NO_RULE_MATCHED, unknown, None, None, None, (), (), diagnostics, hints,
                reading, ocr_status, combined, (),
            )
        if len(hits) > 1:
            ids = tuple(rule.rule_id for rule, _ in hits)
            high_risk = any(_high_risk(ev.rule) for _, ev in hits)
            return _Outcome(
                MatchStatus.CONFLICT, PauseReason.CONFLICT if high_risk else None, unknown, None, None, None, ids, (),
                diagnostics, hints, reading, ocr_status, combined, (),
            )
        rule, ev = hits[0]
        extraction = extract(ev.rule, pages, loaded.allowed)
        if extraction.missing_required:
            return _Outcome(
                MatchStatus.INCOMPLETE, PauseReason.INCOMPLETE, unknown, rule, ev, extraction, (),
                extraction.missing_required, diagnostics, hints, reading, ocr_status, combined, extraction.warnings,
            )
        return _Outcome(
            MatchStatus.MATCHED, None, ev.rule.doc_type, rule, ev, extraction, (), (), diagnostics, hints, reading,
            ocr_status, combined, extraction.warnings,
        )

    # ------------------------------------------------------------------ #
    # Private: the loop (design section 7.4)
    # ------------------------------------------------------------------ #

    def _advance(self, session: Session, row: _RunRow, loaded: _Loaded) -> StepResult:
        """Process from the cursor until the next pause or the end."""
        while row.cursor < len(row.file_ids):
            record = self._intake.get_file(session, row.case_id, row.file_ids[row.cursor])
            outcome = self._classify(record, loaded)
            # an OCR problem is queued for review, not paused on
            if outcome.reason is not None and outcome.status is not MatchStatus.OCR_PROBLEM:
                return self._pause(row, record, outcome, len(loaded.active))
            self._write_proposal(row, record, outcome, ())
            row.cursor += 1
            row.status, row.paused_at = RunStatus.RUNNING, None
            self._save(row)
        row.status, row.finished_at, row.paused_at = RunStatus.COMPLETE, now().isoformat(), None
        self._save(row)
        return StepResult(self._to_run(row), None)

    def _pause(self, row: _RunRow, record: FileRecord, outcome: _Outcome, active_count: int) -> StepResult:
        self._paused[row.id] = _Paused(record, outcome, active_count)
        row.status, row.paused_at = RunStatus.PAUSED, record.file_id
        self._save(row)
        return StepResult(self._to_run(row), self._payload(row, record, outcome, active_count))

    def _reload(self, session: Session, row: _RunRow) -> StepResult:
        """Re-run the checklist (the run is untouched if it fails), backfill
        every file skipped earlier in this run, then re-check the paused file."""
        loaded = self._checklist(session, row.case_id)
        record = self._intake.get_file(session, row.case_id, row.file_ids[row.cursor])
        still: list[str] = []
        for file_id in row.skipped:
            earlier = self._intake.get_file(session, row.case_id, file_id)
            outcome = self._classify(earlier, loaded)
            if outcome.reason is not None:
                still.append(file_id)
                continue
            self._write_proposal(row, earlier, outcome, ("backfilled after a rule reload",))
            insert_decision(
                self._db, row.case_id, file_id, LogAction.RECLASSIFY, UNKNOWN_PENDING_REVIEW,
                outcome.doc_type.name if outcome.status is MatchStatus.MATCHED else outcome.status.value,
                "backfill after owner reloaded rules", _ACTOR,
                outcome.rule.rule_id if outcome.rule else "", outcome.rule.version if outcome.rule else None,
            )
        row.skipped = still
        outcome = self._classify(record, loaded)
        if outcome.reason is not None and outcome.status is not MatchStatus.OCR_PROBLEM:
            return self._pause(row, record, outcome, len(loaded.active))
        self._paused.pop(row.id, None)
        self._write_proposal(row, record, outcome, ())
        row.cursor += 1
        row.status, row.paused_at = RunStatus.RUNNING, None
        self._save(row)
        return self._advance(session, row, loaded)

    def _current_pause(self, session: Session, row: _RunRow) -> _Paused:
        """The paused file's outcome, recomputed if this process did not
        produce the pause (the classification is deterministic)."""
        paused = self._paused.get(row.id)
        if paused is None:
            loaded = self._checklist(session, row.case_id)
            record = self._intake.get_file(session, row.case_id, row.file_ids[row.cursor])
            paused = _Paused(record, self._classify(record, loaded), len(loaded.active))
            self._paused[row.id] = paused
        return paused

    # ------------------------------------------------------------------ #
    # Private: what the human sees (SCANNER section 3)
    # ------------------------------------------------------------------ #

    def _payload(self, row: _RunRow, record: FileRecord, o: _Outcome, active_count: int) -> PausePayload:
        return PausePayload(
            file_id=record.file_id,
            original_filename=record.original_filename,
            medium=record.medium,
            ocr_char_count=o.reading.char_count,
            pages=record.pages if record.pages is not None else o.reading.total_pages,
            ocr_quality_status=o.ocr_status,
            text_pages=o.reading.raw_pages,
            diagnostics=o.diagnostics,
            hints=o.hints,
            reason=o.reason or PauseReason.NO_RULE_MATCHED,
            conflicting_rule_ids=o.conflicting,
            missing_fields=o.missing_fields,
            position=row.cursor + 1,
            total=len(row.file_ids),
            active_rule_count=active_count,
        )

    # ------------------------------------------------------------------ #
    # Private: recording (append-only; SCANNER section 10)
    # ------------------------------------------------------------------ #

    def _write_proposal(self, row: _RunRow, record: FileRecord, o: _Outcome, notes: tuple[str, ...]) -> int:
        rule = o.rule
        matched = o.status is MatchStatus.MATCHED
        doc_type = o.doc_type  # the sentinel unless MATCHED (see _classify)
        basis = doc_type.event_date_basis
        privilege = doc_type.default_privilege_class
        fields: tuple[tuple[str, str], ...] = ()
        extracted: tuple[tuple[str, str], ...] = ()
        success: tuple[tuple[str, bool], ...] = ()
        event_date = None
        if o.extraction is not None:
            fields, extracted, success = o.extraction.fields, o.extraction.extracted, o.extraction.extractor_success
        if matched and rule is not None:
            basis = rule.definition.event_date_basis_override or basis
            privilege = rule.definition.privilege_class_override or privilege
            if doc_type.event_date_field:
                value = dict(fields).get(doc_type.event_date_field)
                event_date = parse_date(value) if value else None
        warnings = list(o.warnings) + list(o.combined) + list(notes)
        previous = self._latest_row(row, record.file_id)
        if previous is not None:
            prev_id, prev_status, prev_warnings = previous
            if any(ABORTED_AT_NOTE in w for w in load_strings(prev_warnings)):
                warnings.append(f"supersedes {prev_id}, recorded when {row.run_id} was aborted at this file")
            else:
                warnings.append(f"supersedes an earlier proposal for this file in {row.run_id} (was {prev_status})")
        cluster_id = subgroup_key = ""
        if matched and rule is not None:
            cluster_id = f"{row.run_id}-{rule.rule_id}"
            field_map = dict(fields)
            subgroup_key = dump_json({axis: field_map.get(axis) for axis in doc_type.subgroup_axes})
        return self._write(
            "INSERT INTO catalog_proposals (case_id, file_id, run_id, proposed_at, match_status, rule_id, rule_version,"
            " rule_status, conflicting_rule_ids, doc_type, document_family, proposed_fields, extracted_fields,"
            " extractor_success, event_date, event_date_basis, privilege_class, ocr_quality_status, needs_reocr,"
            " ocr_char_count, ocr_chars_per_page_avg, source_context, matched_anchors, possible_combined_pdf,"
            " review_warnings, cluster_id, subgroup_key, review_status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row.case_id, record.file_id, row.run_id, now().isoformat(), o.status.value,
                rule.rule_id if rule else None, rule.version if rule else None, rule.status.value if rule else None,
                dump_json(list(o.conflicting)), doc_type.name, doc_type.family,
                dump_json(list(fields)), dump_json(list(extracted)), dump_json(list(success)),
                event_date.isoformat() if event_date else None, basis.value, privilege.value, o.ocr_status.value,
                int(o.ocr_status in _OCR_PROBLEM), o.reading.char_count,
                round(o.reading.char_count / max(1, len(o.reading.raw_pages)), 1),
                record.source_context.value, dump_anchors(o.evaluation.anchors if o.evaluation else ()),
                int(bool(o.combined)), dump_json(warnings), cluster_id, subgroup_key, ReviewStatus.PENDING.value,
            ),
        )

    def _latest_row(self, row: _RunRow, file_id: str) -> tuple[str, str, str] | None:
        rows = self._query(
            "SELECT id, match_status, review_warnings FROM catalog_proposals"
            " WHERE case_id = ? AND run_id = ? AND file_id = ? ORDER BY id DESC LIMIT 1",
            (row.case_id, row.run_id, file_id),
        )
        if not rows:
            return None
        row_id, status, warnings = rows[0]
        return format_id("P", int(row_id), 6), status, warnings

    def _counts(self, row: _RunRow) -> tuple[tuple[MatchStatus, int], ...]:
        latest: dict[str, MatchStatus] = {}
        for file_id, status in self._query(
            "SELECT file_id, match_status FROM catalog_proposals WHERE case_id = ? AND run_id = ? ORDER BY id",
            (row.case_id, row.run_id),
        ):
            latest[file_id] = MatchStatus(status)
        tally = Counter(latest.values())
        return tuple((status, tally[status]) for status in MatchStatus if tally[status])

    # ------------------------------------------------------------------ #
    # Private: run rows
    # ------------------------------------------------------------------ #

    def _find(self, session: Session, run_id: str) -> _RunRow:
        self._auth.current_user(session)
        row_id = parse_id(run_id, "R")
        rows = [] if row_id is None else self._query(f"SELECT {_RUN_COLUMNS} FROM catalog_runs WHERE id = ?", (row_id,))
        if not rows:
            raise UnknownRunError(run_id)
        return self._from_row(rows[0])

    def _row(self, row_id: int) -> _RunRow:
        return self._from_row(self._query(f"SELECT {_RUN_COLUMNS} FROM catalog_runs WHERE id = ?", (row_id,))[0])

    @staticmethod
    def _from_row(row: tuple) -> _RunRow:
        row_id, case_id, started, finished, status, cursor, file_ids, skipped, paused_at = row
        return _RunRow(
            int(row_id), int(case_id), started, finished, RunStatus(status), int(cursor),
            list(load_strings(file_ids)), list(load_strings(skipped)), paused_at,
        )

    def _save(self, row: _RunRow) -> None:
        self._write(
            "UPDATE catalog_runs SET finished_at = ?, status = ?, cursor = ?, skipped_json = ?, paused_at_file_id = ?"
            " WHERE id = ?",
            (row.finished_at, row.status.value, row.cursor, dump_json(row.skipped), row.paused_at, row.id),
        )

    def _to_run(self, row: _RunRow) -> ClassifierRun:
        return ClassifierRun(
            run_id=row.run_id,
            case_id=row.case_id,
            started_at=datetime.fromisoformat(row.started_at),
            finished_at=datetime.fromisoformat(row.finished_at) if row.finished_at else None,
            status=row.status,
            processed=row.cursor,
            total=len(row.file_ids),
            paused_at_file_id=row.paused_at,
            counts=self._counts(row),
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


def _high_risk(rule: _CompiledRule) -> bool:
    """SCANNER section 8: a high-risk type, or any rule asserting a privilege class."""
    override = rule.definition.privilege_class_override
    return rule.doc_type.high_risk or (override is not None and override is not PrivilegeClass.NONE)
