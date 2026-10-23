"""Phase 3 classifier: rule-driven, pause-on-unknown, proposals only.

Binding documents: SCANNER_OPERATING_RULES.md (runtime contract), CATALOGING_RULES_DESIGN.md
(engine design), CATALOGING_REVISION_SPEC.md, LESSONS_LEARNED.md L14.

What this module does NOT do, by construction:
  * It never classifies without exactly one matching human-authored active rule.
  * It never reads a filename or folder path to classify (those only populate the
    original_path / original_filename columns).
  * It never authors or edits a rule, a registry entry or a vocabulary value.
  * It never writes the inventory sheet. It appends to Doc_Proposals, File_Inventory
    and Decision_Log only (app/proposals.py has no other write path).
  * It never skips past an UNKNOWN, OCR_PROBLEM, INCOMPLETE or high-risk CONFLICT on
    its own: it stops and hands the file to the pause handler (SCANNER section 1).

INTERIM, until later issues land:
  * The file queue is built here by walking --root for PDFs and hashing them (the
    content-blind Phase 1 rebuild is issue #27); provisional F###### ids go in a
    File_Inventory sheet in the per-case workbook.
  * Vocabulary is seeded from docs/spec_gate/03_vocabulary_draft.csv into the
    per-case workbook on first run (the master-ledger Vocabulary sheet is issue #8).
  * Contradiction in the specs, resolved here toward the stricter reading and
    flagged for the owner: SCANNER section 1 and CLAUDE.md say OCR_PROBLEM and
    INCOMPLETE PAUSE, while SCANNER section 9 and RULES_DESIGN section 7.4 say route
    and continue. This module pauses.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app import catalog_config as cfg
from app.filestore import sha256_file
from app.matching import (CONFLICT, INCOMPLETE, MATCHED, OCR_PROBLEM, UNKNOWN, MatchOutcome,
                          NormalizedPage, normalize_pages, ocr_quality, per_file_match)
from app.models import Settings
from app.proposals import ProposalStore, now_iso
from app.registry import (CatalogLoadError, Registry, Vocabulary, load_registry, load_rule_file,
                          load_rules)

PAUSE_STATUSES = (UNKNOWN, OCR_PROBLEM, INCOMPLETE)
SKIP, ABORT, RELOAD = "skip", "abort", "reload"
# Warning text on the row recorded for the file a run was aborted at. That file was never
# resolved, so a resume must pause on it again (SCANNER section 1).
ABORTED_AT_NOTE = "run aborted by owner at file"


class RunStartError(Exception):
    """The run-start checklist (SCANNER section 15) failed; nothing was touched."""

    def __init__(self, errors: List[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


@dataclass
class FileRecord:
    file_id: str
    path: Path
    sha256: str
    original_filename: str
    source_context: str


@dataclass
class FileState:
    file: FileRecord
    raw_pages: List[str]
    pages: List[NormalizedPage]
    ocr: Dict[str, Any]
    outcome: MatchOutcome
    total_pages: int = 0


@dataclass
class PausePayload:
    state: FileState
    position: int
    total: int
    reason: str
    rule_library_size: int


@dataclass
class RunResult:
    run_id: str
    status: str                               # COMPLETE | ABORTED
    processed: int = 0
    paused_at: Optional[int] = None
    counts: Dict[str, int] = field(default_factory=dict)


PauseHandler = Callable[[PausePayload], str]


# --------------------------------------------------------------------------- #
# Reading files (content only; the path is never used to classify)
# --------------------------------------------------------------------------- #

def is_pdf(path: Path) -> bool:
    if path.suffix.lower() not in cfg.PDF_EXTENSIONS:
        return False
    try:
        with open(path, "rb") as fh:
            return fh.read(5) == b"%PDF-"
    except OSError:
        return False


def discover(root: Path) -> Tuple[List[Path], int]:
    """(PDFs in a stable order, count of other files that go to the deferred queue)."""
    pdfs, other = [], 0
    for p in sorted(Path(root).rglob("*")):
        if p.is_file():
            if is_pdf(p):
                pdfs.append(p)
            else:
                other += 1
    return pdfs, other


def extract_first_pages(path: Path, window: int) -> Tuple[List[str], int, bool]:
    """(text of the first `window` pages, total pages, extraction_failed)."""
    try:
        import fitz   # PyMuPDF
        with fitz.open(path) as doc:
            total = doc.page_count
            return [doc[i].get_text() for i in range(min(window, total))], total, False
    except Exception:
        return [], 0, True


# --------------------------------------------------------------------------- #
# What the human sees at a pause (SCANNER section 3, in that order)
# --------------------------------------------------------------------------- #

def pause_reason(outcome: MatchOutcome, rule_count: int) -> str:
    if outcome.status == OCR_PROBLEM:
        o = outcome.ocr
        return (f"OCR appears to have failed ({o['ocr_char_count_first5pages']} characters across "
                f"{o['pages_read']} page(s), status {o['ocr_quality_status']}); needs re-OCR or manual review.")
    if outcome.status == UNKNOWN:
        return ("No existing rule matched." if rule_count else
                "No rules are loaded for this case, so nothing can match.")
    if outcome.status == CONFLICT:
        return (f"Rules {' and '.join(outcome.conflicting_rule_ids)} both matched on a high-risk "
                "document type; need disambiguation.")
    if outcome.status == INCOMPLETE:
        return (f"Rule {outcome.rule.rule_id} matched but these required fields could not be filled: "
                f"{', '.join(outcome.missing_required_fields)}.")
    return outcome.status


def format_pause(p: PausePayload) -> str:
    s, o = p.state, p.state.outcome
    medium = "pdf_scanned" if s.ocr["ocr_quality_status"] == "EMPTY_TEXT" else "pdf_text"
    lines = [
        "",
        f"PAUSED at file {p.position} of {p.total}",
        "=" * 60,
        f"1. File ID: {s.file.file_id}    Original filename (reference only, never used to classify): "
        f"{s.file.original_filename}",
        f"2. Medium: {medium}",
        f"3. OCR/text status: {s.ocr['ocr_char_count_first5pages']} chars, {s.ocr['pages_read']} page(s) read "
        f"of {s.total_pages}, quality {s.ocr['ocr_quality_status']}",
        "4. First pages of text:",
    ]
    for pg, raw in enumerate(s.raw_pages, 1):
        lines.append(f"   --- page {pg} ---")
        for n, text in enumerate(raw.split("\n"), 1):
            if text.strip():
                lines.append(f"   {n:>4}: {text}")
    lines.append("5. Partial-match diagnostics (every rule):")
    if o.rule_results:
        lines += [f"   {r.summary()}" for r in o.rule_results]
    else:
        lines.append("   (no active rules loaded)")
    lines += [
        "6. Doc-type hints: none generated. Hints are display-only and this engine keeps no keyword "
        "heuristics (L14); use the diagnostics above.",
        f"7. Pause reason: {p.reason}",
        "",
        "Options: [s]kip (mark UNKNOWN_PENDING_REVIEW and continue)   "
        "[r]eload (after you edit rules/, doc_types/ or the Vocabulary sheet)   [a]bort",
    ]
    return "\n".join(lines)


def cli_pause_handler(payload: PausePayload) -> str:
    print(format_pause(payload))
    while True:
        try:
            answer = input("> ").strip().lower()
        except EOFError:
            print("(no input available: aborting so nothing is guessed)")
            return ABORT
        if answer in ("s", "skip"):
            return SKIP
        if answer in ("r", "reload"):
            return RELOAD
        if answer in ("a", "abort", "stop"):
            return ABORT
        print("Please answer s, r or a.")


# --------------------------------------------------------------------------- #
# The run
# --------------------------------------------------------------------------- #

class ClassifierRun:
    def __init__(self, case_no: str, settings: Settings, root: Path, source_context: str,
                 store: ProposalStore, rules_dir: Path, registry_dir: Path, vocabulary_csv: Path,
                 pause_handler: PauseHandler, out: Callable[[str], None] = print,
                 resume_run_id: str = ""):
        self.case_no, self.settings, self.root = case_no, settings, Path(root)
        self.source_context = source_context
        self.store, self.rules_dir, self.registry_dir = store, Path(rules_dir), Path(registry_dir)
        self.vocabulary_csv = Path(vocabulary_csv)
        self.handler, self.out, self.resume_run_id = pause_handler, out, resume_run_id
        self.vocab: Optional[Vocabulary] = None
        self.registry: Optional[Registry] = None
        self.rules: List[Any] = []
        self.queue: List[FileRecord] = []
        self.deferred_count = 0
        self.run_id = ""
        self._pending_rows: List[Dict[str, Any]] = []
        self._last_row_for_file: Dict[str, Dict[str, Any]] = {}
        self._aborted_rows: Dict[str, Dict[str, Any]] = {}
        self._decisions: List[Dict[str, Any]] = []
        self._clusters: Dict[str, str] = {}
        self._unmatched: List[FileState] = []
        self._counts: Dict[str, int] = {}

    # ---- run-start checklist (SCANNER section 15) -------------------------------------------
    def _load_library(self) -> List[str]:
        errors: List[str] = []
        try:
            self.vocab = self.store.vocabulary()
            self.registry = load_registry(self.registry_dir, self.vocab)
            library = load_rules(self.rules_dir, self.registry, self.vocab, self.settings)
            self.rules = library.rules
            self._skipped = library.skipped
        except CatalogLoadError as exc:
            errors += exc.errors
        return errors

    def start(self) -> List[str]:
        """Run the checklist, build the queue. Returns the report lines; raises RunStartError."""
        errors: List[str] = []
        created = self.store.ensure(self.vocabulary_csv)
        missing = self.settings.missing_template_variables()
        if missing:
            errors.append("Empty template variables (hard stop): " + ", ".join(missing))
        errors += self._load_library()
        if not self.root.is_dir():
            errors.append(f"--root is not a reachable folder: {self.root}")
        if self.vocab is not None and not self.vocab.has("source_context", self.source_context):
            errors.append(f"source_context {self.source_context!r} is not a Vocabulary value")
        if errors:
            raise RunStartError(errors)

        pdfs, self.deferred_count = discover(self.root)
        digests = {p: sha256_file(p) for p in pdfs}
        mapping = self.store.upsert_files([{
            "sha256": digests[p], "original_path": str(p), "original_filename": p.name,
            "medium": "pdf", "mime_type": "application/pdf", "byte_size": p.stat().st_size,
            "source_context": self.source_context, "phase2_status": "ready_for_phase3",
            "batch_id": "interim-classifier-walk"} for p in pdfs])
        self.queue = [FileRecord(mapping[(digests[p], str(p))], p, digests[p], p.name, self.source_context)
                      for p in pdfs]
        done: set = set()
        if self.resume_run_id:
            latest = {r["file_id"]: r for r in self.store.proposals()
                      if r.get("proposal_run_id") == self.resume_run_id}
            self._aborted_rows = {fid: r for fid, r in latest.items()
                                  if ABORTED_AT_NOTE in (r.get("review_warnings_json") or "")}
            done = set(latest) - set(self._aborted_rows)
        self.run_id = self.resume_run_id or self.store.next_run_id()
        self.queue = [f for f in self.queue if f.file_id not in done]
        return [
            f"1. Case: {self.case_no}   rules directory: {self.rules_dir}",
            f"2. Doc-type registry: {self.registry.path}   registered doc types: {len(self.registry)}",
            f"3. Vocabulary: {self.vocab.source}"
            + ("   (seeded just now from " + str(self.vocabulary_csv) + ")" if created else ""),
            "4. Settings: all eight template variables resolved",
            f"5. Rule library: {len(self.rules)} active rule(s) loaded; "
            f"{len(self._skipped)} draft/retired/superseded skipped; 0 rejected",
            f"6. Queue: {len(self.queue)} PDF(s) in scope; {self.deferred_count} non-PDF file(s) deferred",
            f"7. Resume state: {'resuming ' + self.run_id if self.resume_run_id else 'fresh run ' + self.run_id}",
            f"8. Prior proposals still PENDING review: {self.store.pending_count()}",
        ]

    # ---- matching helpers ----------------------------------------------------------------
    def _match(self, s: FileState) -> MatchOutcome:
        return per_file_match(s.pages, self.rules, self.registry, self.vocab, self.settings, s.ocr)

    def _needs_pause(self, o: MatchOutcome) -> bool:
        return o.status in PAUSE_STATUSES or o.is_high_risk_conflict(self.registry)

    def _reload(self) -> bool:
        errors = self._load_library()
        if errors:
            self.out("Reload FAILED; nothing was changed. Fix these and reload again:")
            for e in errors:
                self.out(f"  - {e}")
            return False
        self.out(f"Reloaded: {len(self.rules)} active rule(s), {len(self.registry)} doc type(s).")
        return True

    # ---- recording (append-only) -----------------------------------------------------------
    def _cluster(self, o: MatchOutcome) -> Tuple[str, str]:
        if o.status != MATCHED or o.rule is None:
            return "", ""
        cid = self._clusters.setdefault(o.rule.rule_id, f"C{len(self._clusters) + 1:04d}")
        axes = self.registry.get(o.doc_type).subgroup_axes
        return cid, json.dumps({a: o.fields.get(a) for a in axes}, sort_keys=True, default=str)

    def _record(self, s: FileState, warnings: Optional[List[str]] = None) -> None:
        o = s.outcome
        prev = self._last_row_for_file.get(s.file.file_id)
        warn = list(o.warnings) + list(warnings or [])
        if prev is not None:
            warn.append(f"supersedes an earlier proposal for this file in {self.run_id} "
                        f"(was {prev['match_status']})")
        aborted = self._aborted_rows.pop(s.file.file_id, None)
        if aborted is not None:
            warn.append(f"supersedes {aborted.get('proposal_id', '')}, recorded when {self.run_id} "
                        f"was aborted at this file")
        cid, sub = self._cluster(o)
        row = {
            "file_id": s.file.file_id, "proposal_run_id": self.run_id, "proposal_timestamp": now_iso(),
            "match_status": o.status,
            "proposed_rule_id": o.rule.rule_id if o.rule else "", "rule_version": o.rule.version if o.rule else "",
            "rule_status": o.rule.status if o.rule else "",
            "conflicting_rule_ids": json.dumps(o.conflicting_rule_ids),
            "proposed_doc_type": o.doc_type if o.status in (MATCHED, INCOMPLETE) else "unknown_pending_review",
            "document_family": o.family if o.status in (MATCHED, INCOMPLETE) else "unknown",
            "proposed_fields_json": json.dumps(o.fields, sort_keys=True, default=str),
            "extracted_fields_json": json.dumps(o.extracted, sort_keys=True, default=str),
            "extractor_success_json": json.dumps(o.extractor_success, sort_keys=True),
            "proposed_event_date": o.event_date, "proposed_event_date_basis": o.event_date_basis,
            "proposed_privilege_class": o.privilege_class,
            "ocr_quality_status": o.ocr["ocr_quality_status"], "needs_reocr": o.ocr["needs_reocr"],
            "ocr_char_count_first5pages": o.ocr["ocr_char_count_first5pages"],
            "ocr_chars_per_page_avg": o.ocr["ocr_chars_per_page_avg"],
            "source_context": s.file.source_context,
            "matched_anchors_json": json.dumps([a.as_dict() for a in o.anchors]),
            "possible_combined_pdf": o.possible_combined_pdf,
            "review_warnings_json": json.dumps(warn),
            "proposal_cluster_id": cid, "proposal_subgroup_key": sub, "review_status": "PENDING",
        }
        self._pending_rows.append(row)
        self._last_row_for_file[s.file.file_id] = row
        self._counts[o.status] = self._counts.get(o.status, 0) + (0 if prev else 1)

    def _log(self, s: FileState, action: str, frm: str, to: str, reason: str, rule: Any = None) -> None:
        self._decisions.append({
            "doc_id_or_file_id_or_proposal_id": s.file.file_id, "action": action, "from_value": frm,
            "to_value": to, "reason": reason, "actor": "classifier",
            "rule_id": rule.rule_id if rule else "", "rule_version": rule.version if rule else ""})

    def _flush(self) -> None:
        if self._pending_rows:
            ids = self.store.allocate_proposal_ids(len(self._pending_rows))
            for pid, row in zip(ids, self._pending_rows):
                row["proposal_id"] = pid
            self.store.append_proposals(self._pending_rows)
            self._pending_rows = []
        if self._decisions:
            self.store.log_decisions(self._decisions)
            self._decisions = []

    def _backfill(self) -> None:
        """After a reload, re-run files skipped as UNKNOWN against the new rule set (SCANNER section 4(a))."""
        still: List[FileState] = []
        for s in self._unmatched:
            new = self._match(s)
            if new.status == UNKNOWN:
                s.outcome = new
                still.append(s)
                continue
            old = s.outcome.status
            s.outcome = new
            self._record(s, [f"backfilled after a rule reload ({old} -> {new.status})"])
            self._log(s, "reclassify", "UNKNOWN_PENDING_REVIEW", new.status,
                      "backfill after owner reloaded rules", new.rule)
            self.out(f"  backfill: {s.file.file_id} {old} -> {new.status}"
                     + (f" via {new.rule.rule_id}" if new.rule else ""))
        self._unmatched = still

    # ---- the loop (RULES_DESIGN section 7.4) --------------------------------------------------
    def run(self) -> RunResult:
        total = len(self.queue)
        window = self.settings.first_pages_ocr_window
        result = RunResult(self.run_id, "COMPLETE")
        for pos, f in enumerate(self.queue, 1):
            raw, tp, failed = extract_first_pages(f.path, window)
            pages = normalize_pages(raw)
            ocr = ocr_quality(pages, self.settings, failed)
            s = FileState(f, raw, pages, ocr, per_file_match(pages, self.rules, self.registry, self.vocab,
                                                            self.settings, ocr), tp)
            while self._needs_pause(s.outcome):
                self._flush()
                reason = pause_reason(s.outcome, len(self.rules))
                decision = self.handler(PausePayload(s, pos, total, reason, len(self.rules)))
                if decision == ABORT:
                    self._record(s, [f"{ABORTED_AT_NOTE} {pos} of {total}"])
                    self._flush()
                    return RunResult(self.run_id, "ABORTED", result.processed, pos, dict(self._counts))
                if decision == SKIP:
                    note = "owner chose to skip (SCANNER_OPERATING_RULES section 4(d))"
                    self._record(s, [note])
                    if s.outcome.status == UNKNOWN:
                        self._unmatched.append(s)
                        self._log(s, "classify", "", "UNKNOWN_PENDING_REVIEW", note)
                    break
                if decision == RELOAD:
                    if self._reload():
                        s.outcome = self._match(s)
                        self._backfill()
                    continue
                raise ValueError(f"pause handler returned {decision!r}; expected skip, reload or abort")
            else:
                self._record(s)
            result.processed = pos
        self._flush()
        result.counts = dict(self._counts)
        return result


# --------------------------------------------------------------------------- #
# Dry-run for a new or edited rule (SCANNER section 12)
# --------------------------------------------------------------------------- #

def dry_run(rule_path: Path, root: Path, settings: Settings, registry: Registry, vocab: Vocabulary,
            active_rules: List[Any]) -> List[str]:
    """Apply ONE rule (any status) to every PDF under root. Writes nothing."""
    rule = load_rule_file(rule_path, registry, vocab, settings)
    pdfs, _ = discover(root)
    new_matches, conflicts, extractor_ok, extractor_total = [], [], 0, 0
    for p in pdfs:
        raw, _, failed = extract_first_pages(p, settings.first_pages_ocr_window)
        pages = normalize_pages(raw)
        ocr = ocr_quality(pages, settings, failed)
        if ocr["ocr_quality_status"] in ("EMPTY_TEXT", "OCR_ERROR"):
            continue
        out = per_file_match(pages, [rule] + [r for r in active_rules if r.rule_id != rule.rule_id],
                             registry, vocab, settings, ocr)
        hit = [r for r in out.rule_results if r.rule.rule_id == rule.rule_id and r.matched]
        if not hit:
            continue
        if out.status == CONFLICT:
            conflicts.append((p.name, out.conflicting_rule_ids))
        else:
            new_matches.append((p.name, hit[0].required_hits))
            extractor_total += len(out.extractor_success)
            extractor_ok += sum(out.extractor_success.values())
    lines = [f"Dry-run of {rule.rule_id} v{rule.version} (status {rule.status}) over {len(pdfs)} PDF(s); nothing written.",
             f"Files that would newly match: {len(new_matches)}"]
    for name, hits in new_matches:
        lines.append(f"  {name}: " + "; ".join(f"{h.anchor_class} p{h.page} l{h.line}" for h in hits))
    lines.append(f"Files that would now produce CONFLICT: {len(conflicts)}")
    for name, ids in conflicts:
        lines.append(f"  {name}: {', '.join(ids)}")
    lines.append(f"Extractor success: {extractor_ok}/{extractor_total}")
    lines.append("Activation is a separate step: edit rule_status to active yourself.")
    return lines


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.classifier",
                                 description="Rule-driven PDF classifier; pauses on anything it cannot classify.")
    ap.add_argument("--case", required=True, help="case folder name under cases/ (e.g. 20-CVD-6144)")
    ap.add_argument("--root", required=True, help="folder of PDFs to classify")
    ap.add_argument("--source-context", required=True, help="Vocabulary source_context value, e.g. local_disk")
    ap.add_argument("--resume", default="", help="resume a paused run id (e.g. R0001)")
    ap.add_argument("--dry-run", default="", metavar="RULE_FILE", help="apply one rule file to --root and exit")
    ap.add_argument("--cases-dir", default=str(cfg.CASES_DIR))
    args = ap.parse_args(argv)

    from app import db
    settings = db.load_settings()
    case_dir = Path(args.cases_dir) / args.case
    store = ProposalStore(case_dir / cfg.PROPOSALS_WORKBOOK_NAME)
    run = ClassifierRun(args.case, settings, Path(args.root), args.source_context, store,
                        case_dir / cfg.RULES_SUBDIR, cfg.DOC_TYPES_DIR, cfg.DEFAULT_VOCABULARY_CSV,
                        cli_pause_handler, resume_run_id=args.resume)
    try:
        report = run.start()
    except RunStartError as exc:
        print("RUN-START CHECKLIST FAILED. Nothing was touched.")
        for e in exc.errors:
            print(f"  - {e}")
        return 1
    if args.dry_run:
        print("\n".join(dry_run(Path(args.dry_run), Path(args.root), settings, run.registry, run.vocab, run.rules)))
        return 0
    print("Run-start checklist:")
    print("\n".join("  " + line for line in report))
    result = run.run()
    if result.status == "ABORTED":
        print(f"\nABORTED at file {result.paused_at}. Proposals so far are in {store.path}. "
              f"Resume with --resume {result.run_id}.")
        return 2
    print(f"\nRun {result.run_id} complete: {result.processed} file(s). Counts: {result.counts}. "
          f"Proposals are in {store.path}; nothing was promoted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
