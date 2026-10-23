"""Pure per-file matching for the cataloging classifier (RULES_DESIGN section 7.3).

No I/O, no user interaction, and no filename or folder path anywhere: the only inputs
are the text of the first pages, the loaded rules, the registry and Settings.
Outcomes are binary (a rule matches or it does not). There is no confidence score and
no "best guess" (SCANNER_OPERATING_RULES sections 1, 2, 14).
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app import catalog_config as cfg
from app.caseno import normalize_case_no, parse_case_no
from app.models import Settings
from app.registry import (CompiledTerm, DocType, Registry, Rule, Vocabulary,
                          parse_flags, substitute_field_value, validate_field_value)

MATCHED, UNKNOWN, CONFLICT, INCOMPLETE, OCR_PROBLEM = (
    "MATCHED", "UNKNOWN", "CONFLICT", "INCOMPLETE", "OCR_PROBLEM")

_SOFT_HYPHEN = "­"
_CASE_LIKE_RE = re.compile(r"(?<![0-9A-Za-z])\d{2}[\s-]?CV[A-Z]?[\s-]?\d{5,6}(?:[\s-]\d{3})?(?![0-9A-Za-z])",
                           re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Text normalization (RULES_DESIGN section 5.6)
# --------------------------------------------------------------------------- #

@dataclass
class NormalizedPage:
    number: int                       # 1-based page number
    text: str                         # whitespace-normalized, soft hyphens and end-of-line hyphens removed
    line_starts: List[int]            # offset in `text` where each kept line begins
    line_numbers: List[int]           # original 1-based line number of each kept line

    def line_at(self, offset: int) -> int:
        i = max(0, bisect.bisect_right(self.line_starts, offset) - 1)
        return self.line_numbers[i] if self.line_numbers else 1


def normalize_page(number: int, raw: str) -> NormalizedPage:
    raw = (raw or "").replace(_SOFT_HYPHEN, "").replace("-\n", "")
    parts: List[str] = []
    starts: List[int] = []
    numbers: List[int] = []
    offset = 0
    for n, line in enumerate(raw.split("\n"), 1):
        norm = " ".join(line.split())
        if not norm:
            continue
        if parts:
            offset += 1                      # the joining space
        starts.append(offset)
        numbers.append(n)
        parts.append(norm)
        offset += len(norm)
    return NormalizedPage(number, " ".join(parts), starts, numbers)


def normalize_pages(raw_pages: List[str]) -> List[NormalizedPage]:
    return [normalize_page(i, t) for i, t in enumerate(raw_pages, 1)]


# --------------------------------------------------------------------------- #
# OCR quality gate (SCANNER_OPERATING_RULES section 9) - runs before any rule
# --------------------------------------------------------------------------- #

def ocr_quality(pages: List[NormalizedPage], settings: Settings, extraction_failed: bool = False) -> Dict[str, Any]:
    total = sum(len(p.text) for p in pages)
    n = max(1, len(pages))
    avg = total / n
    if extraction_failed:
        status = "OCR_ERROR"
    elif total < settings.ocr_empty_text_threshold:
        status = "EMPTY_TEXT"
    elif total < settings.ocr_low_text_threshold or avg < settings.ocr_low_text_per_page_threshold:
        status = "LOW_TEXT"
    else:
        status = "OK"
    return {
        "ocr_char_count_first5pages": total,
        "ocr_chars_per_page_avg": round(avg, 1),
        "ocr_quality_status": status,
        "needs_reocr": status in ("EMPTY_TEXT", "OCR_ERROR"),
        "pages_read": len(pages),
    }


# --------------------------------------------------------------------------- #
# Term matching
# --------------------------------------------------------------------------- #

@dataclass
class TermHit:
    term: str
    normalized_term: str
    page: int
    line: int
    char_start: int
    char_end: int
    match_mode: str
    anchor_class: str

    def as_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def find_term(term: CompiledTerm, pages: List[NormalizedPage]) -> Optional[TermHit]:
    for p in pages:
        m = term.regex.search(p.text)
        if m:
            return TermHit(term.text, term.normalized_term, p.number, p.line_at(m.start()),
                           m.start(), m.end(), term.match_mode, term.anchor_class)
    return None


@dataclass
class RuleResult:
    """Diagnostics for ONE rule against ONE file; produced for every rule, matched or not."""
    rule: Rule
    required_hits: List[TermHit]
    missed_terms: List[str]
    forbidden_hit: Optional[str]

    @property
    def matched(self) -> bool:
        return not self.missed_terms and self.forbidden_hit is None

    def summary(self) -> str:
        total = len(self.required_hits) + len(self.missed_terms)
        s = f"{self.rule.rule_id} matched {len(self.required_hits)}/{total}"
        if self.missed_terms:
            s += ", missing: {" + ", ".join(self.missed_terms) + "}"
        if self.forbidden_hit:
            s += f", forbidden term present: {self.forbidden_hit}"
        return s


def evaluate_rule(rule: Rule, pages: List[NormalizedPage]) -> RuleResult:
    forbidden = next((t.normalized_term for t in rule.forbidden if find_term(t, pages)), None)
    hits, missed = [], []
    for t in rule.required:
        h = find_term(t, pages)
        (hits if h else missed).append(h or t.normalized_term)
    return RuleResult(rule, hits, missed, forbidden)


# --------------------------------------------------------------------------- #
# Outcome
# --------------------------------------------------------------------------- #

@dataclass
class MatchOutcome:
    status: str
    ocr: Dict[str, Any]
    rule_results: List[RuleResult] = field(default_factory=list)
    rule: Optional[Rule] = None
    conflicting_rule_ids: List[str] = field(default_factory=list)
    doc_type: str = "unknown_pending_review"
    family: str = "unknown"
    fields: Dict[str, Any] = field(default_factory=dict)
    extracted: Dict[str, Any] = field(default_factory=dict)
    extractor_success: Dict[str, bool] = field(default_factory=dict)
    missing_required_fields: List[str] = field(default_factory=list)
    event_date: str = ""
    event_date_basis: str = "unknown"
    privilege_class: str = cfg.NO_PRIVILEGE
    anchors: List[TermHit] = field(default_factory=list)
    possible_combined_pdf: bool = False
    warnings: List[str] = field(default_factory=list)

    def is_high_risk_conflict(self, registry: Registry) -> bool:
        """SCANNER section 8: any matching rule on a high-risk type, or with a privilege class."""
        if self.status != CONFLICT:
            return False
        for r in self.rule_results:
            if not r.matched:
                continue
            dt = registry.get(r.rule.doc_type)
            priv = r.rule.privilege_class_override or (dt.default_privilege_class if dt else cfg.NO_PRIVILEGE)
            if r.rule.doc_type in cfg.HIGH_RISK_DOC_TYPES or priv != cfg.NO_PRIVILEGE:
                return True
        return False


def detect_combined_pdf(pages: List[NormalizedPage]) -> bool:
    """Heuristic flag only (never splits): more than one distinct case number in the first pages."""
    seen = set()
    for p in pages:
        for m in _CASE_LIKE_RE.finditer(p.text):
            parsed = parse_case_no(normalize_case_no(m.group(0)))
            if parsed:
                seen.add((parsed.year, parsed.kind, parsed.seq))
    return len(seen) > 1


def _extract(dt: DocType, rule: Rule, pages: List[NormalizedPage], vocab: Vocabulary,
             settings: Settings, out: MatchOutcome) -> None:
    fields: Dict[str, Any] = {k: substitute_field_value(v, settings) for k, v in rule.fields.items()}
    for fname, spec in dt.fields.items():
        if fname in fields:
            continue
        ex = rule.extractors.get(fname) or dt.default_extractors.get(fname)
        if not ex:
            continue
        rx = re.compile(ex["pattern"], parse_flags(ex.get("flags", "")))
        raw_value = None
        for p in pages:
            m = rx.search(p.text)
            if m:
                raw_value = m.group(1) if rx.groups else m.group(0)
                break
        if raw_value is None:
            out.extractor_success[fname] = False
            continue
        ok, norm, why = validate_field_value(spec, raw_value, vocab)
        out.extracted[fname] = norm if ok else raw_value
        out.extractor_success[fname] = ok
        if ok:
            fields[fname] = norm
        else:
            out.warnings.append(f"extractor for {fname} returned a suspicious value: {why}")
    out.fields = fields


def per_file_match(pages: List[NormalizedPage], rules: List[Rule], registry: Registry,
                   vocab: Vocabulary, settings: Settings, ocr: Optional[Dict[str, Any]] = None) -> MatchOutcome:
    """RULES_DESIGN section 7.3. Exactly one matching rule is MATCHED; zero is UNKNOWN;
    two or more is CONFLICT; one with unfilled required fields is INCOMPLETE; an
    unreadable file is OCR_PROBLEM and no rule is applied."""
    ocr = ocr or ocr_quality(pages, settings)
    out = MatchOutcome(UNKNOWN, ocr, possible_combined_pdf=detect_combined_pdf(pages))
    if ocr["ocr_quality_status"] in ("EMPTY_TEXT", "OCR_ERROR"):
        out.status = OCR_PROBLEM
        return out
    out.rule_results = [evaluate_rule(r, pages) for r in rules]
    matched = [r for r in out.rule_results if r.matched]
    if not matched:
        return out
    if len(matched) > 1:
        out.status = CONFLICT
        out.conflicting_rule_ids = [r.rule.rule_id for r in matched]
        return out

    res = matched[0]
    rule = res.rule
    dt = registry.get(rule.doc_type)
    assert dt is not None, "load_rules validates the registry binding"
    out.rule, out.anchors = rule, res.required_hits
    out.doc_type, out.family = dt.name, dt.family
    _extract(dt, rule, pages, vocab, settings, out)
    out.missing_required_fields = [f for f, s in dt.fields.items() if s.required and f not in out.fields]
    out.event_date_basis = rule.event_date_basis_override or dt.event_date_basis
    if dt.event_date_field and dt.event_date_field in out.fields:
        out.event_date = str(out.fields[dt.event_date_field])
    out.privilege_class = rule.privilege_class_override or dt.default_privilege_class
    out.status = INCOMPLETE if out.missing_required_fields else MATCHED
    return out
