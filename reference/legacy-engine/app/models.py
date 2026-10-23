"""Data models for NC Pro-Se Litigation Engine."""
from __future__ import annotations
import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass
class SavedSearch:
    id: Optional[int]
    mode: str           # "attorney" | "case_number" | "party" | "date_range"
    label: str
    params: dict
    primary_case_no: str = ""          # e.g. "20CVD006144-590" — your case
    tracked_party: str = ""            # e.g. "WHITE WESLEY STEVEN"
    tracked_party_role: str = ""       # "OC" | "OP" | "W" | ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_run_at: Optional[str] = None


@dataclass
class CaseRecord:
    id: Optional[int]
    search_id: int
    case_number: str
    style: str
    case_type: str
    status: str
    filed_date: str
    location: str
    judge: str
    events_json: str = "[]"
    detail_hash: str = ""
    row_hash: str = ""
    first_seen_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_seen_at: str = field(default_factory=lambda: datetime.now().isoformat())
    baseline_run: int = 0

    def compute_row_hash(self) -> str:
        payload = "|".join([self.case_number, self.style, self.case_type,
                            self.status, self.filed_date, self.location, self.judge])
        return hashlib.sha256(payload.encode()).hexdigest()

    def compute_detail_hash(self) -> str:
        return hashlib.sha256(self.events_json.encode()).hexdigest()

    def refresh_hashes(self) -> None:
        self.row_hash    = self.compute_row_hash()
        self.detail_hash = self.compute_detail_hash()


@dataclass
class ChangeRecord:
    id: Optional[int]
    run_id: int
    case_number: str
    change_type: str
    old_value: Optional[str]
    new_value: Optional[str]
    detected_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class RunRecord:
    id: Optional[int]
    search_id: int
    started_at: str = field(default_factory=lambda: datetime.now().isoformat())
    finished_at: Optional[str] = None
    cases_seen: int = 0
    changes_found: int = 0
    status: str = "running"
    error_msg: Optional[str] = None


@dataclass
class IntakeItem:
    """One file in the Review Queue before organizing."""
    source_path: str
    detected_date: str = ""
    detected_case_no: str = ""
    doc_type: str = "unknown"
    party: str = ""
    account_name: str = ""
    proposed_name: str = ""
    proposed_folder: str = ""
    confidence: str = "low"
    needs_review: bool = True
    action: str = "accept"
    notes: str = ""
    # From first-page content analysis
    page_text: str = ""          # first ~500 chars of extracted text
    thumbnail: bytes = field(default_factory=bytes)   # PNG bytes of first page


@dataclass
class FileGroup:
    """A cluster of similar IntakeItems for batch review."""
    group_id: str                # e.g. "financial_defendant_bank"
    label: str                   # human-readable e.g. "Defendant Bank Statements"
    doc_type: str
    party: str = ""
    account_name: str = ""
    items: List[IntakeItem] = field(default_factory=list)
    confirmed: bool = False      # user has reviewed this group


@dataclass
class Settings:
    cdp_url: str = "http://127.0.0.1:9222"
    scrape_delay_min: int = 5
    scrape_delay_max: int = 10
    base_folder: str = ""
    primary_case_no: str = ""
    schedule_enabled: int = 0
    schedule_min_min: int = 120
    schedule_max_min: int = 360
    plaintiff_name: str = ""
    defendant_name: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password_enc: str = ""
    notify_recipients: str = ""
    docket_print_folder: str = ""   # dest for "Save Docket PDFs"; empty = default
    dev_verbose: int = 0
    first_run_done: int = 0    # 1 once the first-run wizard has been shown
    advanced_mode: int = 0     # 0 = simple tabs, 1 = show Changes + Gmail tabs
    gmail_credentials_path: str = ''
    gmail_last_scan_date: str = ''
    gmail_search_extra_kw: str = ''
    gmail_search_from_to: str = ''
    gmail_search_date_to: str = ''
    gmail_search_max_results: int = 0

    # --- Cataloging program (CATALOGING_RULES_DESIGN §5.6, REVISION_SPEC §4) ---
    # The eight rule-template variables. plaintiff_name / defendant_name above
    # are the other two. `case_no` is the rule-matching form (e.g. 20-CVD-6144);
    # primary_case_no stays the folder-name form. Canonical formats: spec-gate Q1/Q2.
    plaintiff_counsel: str = ""
    plaintiff_firm: str = ""
    defendant_counsel: str = ""
    defendant_firm: str = ""
    judge_name: str = ""
    case_no: str = ""
    # Thresholds / paths. No magic numbers in code (CLAUDE.md §CONVENTIONS).
    confidence_threshold: float = 0.85
    ocr_empty_text_threshold: int = 50
    ocr_low_text_threshold: int = 500
    ocr_low_text_per_page_threshold: int = 100   # SCANNER section 9: < 100 chars/page average = LOW_TEXT
    first_pages_ocr_window: int = 5
    working_ledger_path: str = ""
    filename_projection_template: str = ""   # Phase 6; empty until authored

    def template_variables(self) -> dict:
        """The eight rule-template variables, keyed as they appear in rules."""
        return {name: getattr(self, name) for name in TEMPLATE_VARIABLES}

    def missing_template_variables(self) -> list:
        """Names of empty template variables. Any entry is a hard stop
        (SCANNER_OPERATING_RULES §15.4)."""
        return [n for n, v in self.template_variables().items() if not str(v).strip()]


TEMPLATE_VARIABLES = (
    "plaintiff_name", "defendant_name", "plaintiff_counsel", "plaintiff_firm",
    "defendant_counsel", "defendant_firm", "judge_name", "case_no",
)
