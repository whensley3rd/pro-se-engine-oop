"""Per-case staging workbook for the cataloging classifier (cases/<case>/doc_proposals.xlsx).

CLAUDE.md names this file as the interim staging area until the master-ledger sheets
land (issue #8). It holds Vocabulary, File_Inventory, Doc_Proposals and Decision_Log.
This module can only create and append to those four sheets: it has no code path to
the inventory sheet, which only a human-gated promotion step may write (CLAUDE.md
hard rules 5 and 6; REVISION_SPEC section 7 criterion 9).

Each call opens the workbook, does its work and closes it; nothing is held open
across a long phase (CLAUDE.md STACK).
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from openpyxl import Workbook, load_workbook

from app.registry import Vocabulary

VOCAB_SHEET = "Vocabulary"
FILE_SHEET = "File_Inventory"
PROPOSAL_SHEET = "Doc_Proposals"
DECISION_SHEET = "Decision_Log"

VOCAB_COLUMNS = ["field_name", "value", "definition", "added_date", "deprecated", "deprecated_date", "deprecated_reason"]
FILE_COLUMNS = ["file_id", "sha256", "intake_date", "original_path", "original_filename", "medium", "mime_type",
                "byte_size", "pages", "ocr_quality_status", "ocr_char_count_first5pages", "ocr_chars_per_page_avg",
                "needs_reocr", "source_context", "batch_id", "last_seen", "phase2_status", "notes"]
# SCANNER_OPERATING_RULES section 10 and REVISION_SPEC section 4.
PROPOSAL_COLUMNS = [
    "proposal_id", "file_id", "proposal_run_id", "proposal_timestamp", "match_status", "proposed_rule_id",
    "rule_version", "rule_status", "conflicting_rule_ids", "proposed_doc_type", "document_family",
    "proposed_fields_json", "extracted_fields_json", "extractor_success_json", "proposed_event_date",
    "proposed_event_date_basis", "proposed_privilege_class", "ocr_quality_status", "needs_reocr",
    "ocr_char_count_first5pages", "ocr_chars_per_page_avg", "source_context", "matched_anchors_json",
    "possible_combined_pdf", "review_warnings_json", "proposal_cluster_id", "proposal_subgroup_key",
    "review_status", "reviewed_by", "reviewed_at", "review_notes", "promoted_to_doc_id"]
DECISION_COLUMNS = ["log_id", "timestamp", "doc_id_or_file_id_or_proposal_id", "action", "from_value",
                    "to_value", "reason", "actor", "rule_id", "rule_version"]

_SHEETS = {VOCAB_SHEET: VOCAB_COLUMNS, FILE_SHEET: FILE_COLUMNS,
           PROPOSAL_SHEET: PROPOSAL_COLUMNS, DECISION_SHEET: DECISION_COLUMNS}


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class ProposalStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    # ---- creation -------------------------------------------------------------------
    def ensure(self, vocabulary_csv: Path) -> bool:
        """Create the workbook if missing and seed Vocabulary from the CSV (Phase 0
        vocabulary lock, interim location). Returns True if it was created."""
        if self.path.exists():
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        wb.remove(wb.active)
        for name, cols in _SHEETS.items():
            wb.create_sheet(name).append(cols)
        with open(vocabulary_csv, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                wb[VOCAB_SHEET].append([r.get(c, "") for c in VOCAB_COLUMNS])
        wb.save(self.path)
        wb.close()
        return True

    def _rows(self, sheet: str) -> List[Dict[str, Any]]:
        wb = load_workbook(self.path, read_only=True)
        try:
            it = wb[sheet].iter_rows(values_only=True)
            header = list(next(it))
            return [dict(zip(header, r)) for r in it if any(v is not None for v in r)]
        finally:
            wb.close()

    def _append(self, sheet: str, columns: List[str], rows: Iterable[Dict[str, Any]]) -> int:
        rows = list(rows)
        if not rows:
            return 0
        wb = load_workbook(self.path)
        try:
            ws = wb[sheet]
            for r in rows:
                ws.append([_cell(r.get(c)) for c in columns])
            wb.save(self.path)
        finally:
            wb.close()
        return len(rows)

    # ---- vocabulary -----------------------------------------------------------------
    def vocabulary(self) -> Vocabulary:
        return Vocabulary.from_rows(self._rows(VOCAB_SHEET), source=f"{self.path}!{VOCAB_SHEET}")

    # ---- file inventory ----------------------------------------------------------------
    def upsert_files(self, records: List[Dict[str, Any]]) -> Dict[Tuple[str, str], str]:
        """Idempotent: identity is (sha256, original_path). Returns {(sha256, path): file_id};
        existing rows keep their permanent file_id."""
        existing = {(r["sha256"], r["original_path"]): r["file_id"] for r in self._rows(FILE_SHEET)}
        n = max([int(str(v)[1:]) for v in existing.values()] or [0])
        new_rows = []
        for rec in records:
            key = (rec["sha256"], rec["original_path"])
            if key not in existing:
                n += 1
                existing[key] = f"F{n:06d}"
                new_rows.append({**rec, "file_id": existing[key], "intake_date": now_iso(), "last_seen": now_iso()})
        self._append(FILE_SHEET, FILE_COLUMNS, new_rows)
        return {(r["sha256"], r["original_path"]): existing[(r["sha256"], r["original_path"])] for r in records}

    # ---- proposals -------------------------------------------------------------------------
    def next_run_id(self) -> str:
        n = max([int(str(r["proposal_run_id"])[1:]) for r in self._rows(PROPOSAL_SHEET)
                 if r.get("proposal_run_id")] or [0])
        return f"R{n + 1:04d}"

    def allocate_proposal_ids(self, count: int) -> List[str]:
        n = max([int(str(r["proposal_id"])[1:]) for r in self._rows(PROPOSAL_SHEET) if r.get("proposal_id")] or [0])
        return [f"P{n + i + 1:06d}" for i in range(count)]

    def append_proposals(self, rows: List[Dict[str, Any]]) -> int:
        return self._append(PROPOSAL_SHEET, PROPOSAL_COLUMNS, rows)

    def proposals(self) -> List[Dict[str, Any]]:
        return self._rows(PROPOSAL_SHEET)

    def pending_count(self) -> int:
        return sum(1 for r in self.proposals() if r.get("review_status") == "PENDING")

    # ---- decision log (append-only) --------------------------------------------------------
    def log_decisions(self, rows: List[Dict[str, Any]]) -> int:
        n = len(self._rows(DECISION_SHEET))
        stamped = [{**r, "log_id": f"L{n + i + 1:06d}", "timestamp": r.get("timestamp") or now_iso()}
                   for i, r in enumerate(rows)]
        return self._append(DECISION_SHEET, DECISION_COLUMNS, stamped)


def _cell(v: Any) -> Any:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return v
