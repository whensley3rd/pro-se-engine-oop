"""The cataloging engine shared by the five production catalog classes.

Pure helpers only: text normalization, term compilation, per-rule
evaluation, field extraction, the doc-type registry and vocabulary loaders,
and the SQLite schema the classes share. Nothing here holds a session or a
connection, and no public class lives here (every public class in
``src/features`` must implement a contract; these are private helpers).

Ported from ``pro-se-litigation-engine/app/matching.py``, ``app/registry.py``
and ``app/caseno.py``. The matching semantics are the design's section 5.6:
case-insensitive, whitespace-normalized, soft-hyphen-stripped, word-bounded
by default; ``{case_no}`` matches every rendering of the case number.
"""

from __future__ import annotations

import bisect
import csv
import email
import email.policy
import json
import re
import sqlite3
import zipfile
from contextlib import nullcontext
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from contracts import (
    TEMPLATE_VARIABLES,
    UNKNOWN_PENDING_REVIEW,
    AnchorHit,
    DocType,
    EventDateBasis,
    FieldSpec,
    FileRecord,
    LogAction,
    MatchMode,
    Medium,
    PrivilegeClass,
    RuleDefinition,
    RuleTerm,
    StorageError,
)

#: Field kinds the registry accepts (CATALOGING_RULES_DESIGN section 4.6).
FIELD_KINDS = ("string", "date", "integer", "enum", "party_ref", "custodian_ref", "event_date_basis_ref")

#: SCANNER_OPERATING_RULES section 8: a CONFLICT on these pauses immediately.
#: A YAML entry may also say ``high_risk: true|false`` explicitly; otherwise
#: membership here or a non-``none`` default privilege class makes it high risk.
HIGH_RISK_DOC_TYPES = frozenset({
    "order_filed", "order_draft",
    "notice_of_hearing",
    "subpoena",
    "discovery_request", "discovery_response",
    "tax_return",
    "bar_correspondence", "agency_correspondence", "law_enforcement_correspondence",
})

_SOFT_HYPHEN = "\u00ad"
_TEMPLATE_RE = re.compile(r"\{([a-z_]+)\}")  # {case_no}; regex quantifiers like {0,40} contain no letters
from core.case_no import CASE_NO_RE as _CASE_NO_RE
_CASE_LIKE_RE = re.compile(
    r"(?<![0-9A-Za-z])\d{2}[\s-]?CV[A-Z]?[\s-]?\d{5,6}(?:[\s-]\d{3})?(?![0-9A-Za-z])", re.IGNORECASE
)
_FLAG_NAMES = {"IGNORECASE": "i", "DOTALL": "s", "MULTILINE": "m"}
_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%B %d, %Y")
_TEXT_EXTENSIONS = (".txt", ".md")
_DOCX_TEXT_RE = re.compile(r"<w:tab/>|<w:br/>|</w:p>|<[^>]+>")  # paragraph ends become newlines
_TAG_RE = re.compile(r"<[^>]+>")
_SHEET_NO_RE = re.compile(r"(\d+)\.xml$")
_SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_DRAWING_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_MAIL_HEADERS = ("From", "To", "Cc", "Date", "Subject")
_RTF_CONTROL_RE = re.compile(r"\\[a-zA-Z]+-?\d* ?|[{}]|\\'[0-9a-f]{2}")

AllowedCheck = Callable[[str, str], bool]
"""``allowed(field_name, value)`` -> whether the vocabulary permits the value."""


# --------------------------------------------------------------------------- #
# Case numbers (app/caseno.py)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _CaseNo:
    year: str
    kind: str
    seq: int
    county: str = ""


def parse_case_no(text: str) -> _CaseNo | None:
    m = _CASE_NO_RE.match(text or "")
    if not m:
        return None
    year, kind, seq, county = m.groups()
    return _CaseNo(year, kind.upper(), int(seq), county or "")


def case_no_regex(text: str) -> re.Pattern[str] | None:
    """A pattern matching every rendering of the case number in free text,
    or ``None`` when ``text`` is not a case number. A different county code
    is a different case and does not match."""
    parsed = parse_case_no(text)
    if not parsed:
        return None
    if parsed.county:
        county = rf"(?:[\s-]?{parsed.county}|(?![\s-]?\d{{3}}(?!\d)))"
    else:
        county = ""
    pattern = rf"(?<![0-9A-Za-z]){parsed.year}[\s-]?{parsed.kind}[\s-]?0*{parsed.seq}{county}(?![0-9A-Za-z])"
    return re.compile(pattern, re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Text normalization (design section 5.6)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _NormalizedPage:
    number: int
    text: str
    line_starts: tuple[int, ...]
    line_numbers: tuple[int, ...]

    def line_at(self, offset: int) -> int:
        if not self.line_numbers:
            return 1
        i = max(0, bisect.bisect_right(self.line_starts, offset) - 1)
        return self.line_numbers[i]


def normalize_page(number: int, raw: str) -> _NormalizedPage:
    raw = (raw or "").replace(_SOFT_HYPHEN, "").replace("-\n", "")
    parts: list[str] = []
    starts: list[int] = []
    numbers: list[int] = []
    offset = 0
    for n, line in enumerate(raw.split("\n"), 1):
        norm = " ".join(line.split())
        if not norm:
            continue
        if parts:
            offset += 1
        starts.append(offset)
        numbers.append(n)
        parts.append(norm)
        offset += len(norm)
    return _NormalizedPage(number, " ".join(parts), tuple(starts), tuple(numbers))


def normalize_pages(raw_pages: tuple[str, ...] | list[str]) -> tuple[_NormalizedPage, ...]:
    return tuple(normalize_page(i, t) for i, t in enumerate(raw_pages, 1))


# --------------------------------------------------------------------------- #
# _Reading an inventoried file (content only; the path never classifies)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _Reading:
    """The first ``window`` pages of a file's text. ``failed`` means the text
    could not be read at all (the OCR gate's ``OCR_ERROR``)."""

    raw_pages: tuple[str, ...]
    total_pages: int | None
    failed: bool

    @property
    def char_count(self) -> int:
        return sum(len(p) for p in self.raw_pages)


def read_pages(record: FileRecord, window: int) -> _Reading:
    path = Path(record.original_path)
    window = max(1, window)
    try:
        if record.medium in (Medium.PDF_TEXT, Medium.PDF_SCANNED):
            return _read_pdf(path, window)
        if record.medium is Medium.TEXT_DOC:
            text = _read_text_document(path)
            if text is None:
                return _Reading((), None, True)
            parts = text.split("\f")
            return _Reading(tuple(parts[:window]), len(parts), False)
    except Exception:  # noqa: BLE001 - any reader failure is an OCR_ERROR, not a crash
        return _Reading((), None, True)
    return _Reading((), None, True)


def _read_pdf(path: Path, window: int) -> _Reading:
    import fitz  # PyMuPDF

    with fitz.open(path) as doc:
        total = doc.page_count
        return _Reading(tuple(doc[i].get_text() for i in range(min(window, total))), total, False)


def _read_text_document(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in _TEXT_EXTENSIONS:
        return path.read_bytes().decode("utf-8", "replace")
    if ext == ".docx":
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", "replace")
        return _DOCX_TEXT_RE.sub(_docx_replacement, xml)
    if ext == ".rtf":
        return _RTF_CONTROL_RE.sub(" ", path.read_bytes().decode("latin-1"))
    if ext == ".xlsx":
        return _xlsx_text(path)
    if ext == ".pptx":
        return _pptx_text(path)
    if ext == ".eml":
        return _eml_text(path)
    return None


def _numbered_parts(zf: zipfile.ZipFile, prefix: str) -> list[str]:
    """``prefix``N.xml members in numeric order (sheet2 before sheet10)."""
    names = [n for n in zf.namelist() if n.startswith(prefix) and _SHEET_NO_RE.search(n) and "/" not in n[len(prefix):]]
    return sorted(names, key=lambda n: int(_SHEET_NO_RE.search(n).group(1)))  # type: ignore[union-attr]


def _xlsx_text(path: Path) -> str:
    """One page per worksheet: cells tab-separated, rows on their own lines."""
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{_SHEET_NS}t")) for si in root.iter(f"{_SHEET_NS}si")]
        sheets = []
        for name in _numbered_parts(zf, "xl/worksheets/sheet"):
            rows = []
            for row in ET.fromstring(zf.read(name)).iter(f"{_SHEET_NS}row"):
                cells = []
                for c in row.iter(f"{_SHEET_NS}c"):
                    kind = c.get("t", "")
                    if kind == "inlineStr":
                        cells.append("".join(t.text or "" for t in c.iter(f"{_SHEET_NS}t")))
                        continue
                    v = c.find(f"{_SHEET_NS}v")
                    value = (v.text or "") if v is not None else ""
                    if kind == "s" and value.isdigit() and int(value) < len(shared):
                        value = shared[int(value)]
                    cells.append(value)
                rows.append("\t".join(cells))
            sheets.append("\n".join(rows))
    return "\f".join(sheets)


def _pptx_text(path: Path) -> str:
    """One page per slide, one line per paragraph."""
    with zipfile.ZipFile(path) as zf:
        slides = []
        for name in _numbered_parts(zf, "ppt/slides/slide"):
            root = ET.fromstring(zf.read(name))
            paras = ["".join(t.text or "" for t in p.iter(f"{_DRAWING_NS}t")) for p in root.iter(f"{_DRAWING_NS}p")]
            slides.append("\n".join(paras))
    return "\f".join(slides)


def _eml_text(path: Path) -> str:
    """The main headers, then the plain-text body (tags stripped if the
    message only has HTML)."""
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    lines = [f"{h}: {msg[h]}" for h in _MAIL_HEADERS if msg[h] is not None]
    body = msg.get_body(preferencelist=("plain", "html"))  # type: ignore[attr-defined]
    text = body.get_content() if body is not None else ""
    if body is not None and body.get_content_type() == "text/html":
        text = _TAG_RE.sub(" ", text)
    return "\n".join(lines) + "\n\n" + text


def _docx_replacement(m: re.Match[str]) -> str:
    tag = m.group(0)
    if tag == "<w:tab/>":
        return "\t"
    if tag == "<w:br/>" or tag == "</w:p>":
        return "\n"
    return ""


def combined_pdf_markers(pages: tuple[_NormalizedPage, ...]) -> tuple[str, ...]:
    """Heuristic only (never splits): when the first pages name more than one
    case number, one ``page N: <numbers>`` marker per page that names any."""
    seen: set[str] = set()
    markers = []
    for p in pages:
        found = []
        for m in _CASE_LIKE_RE.finditer(p.text):
            parsed = parse_case_no(m.group(0))
            if parsed:
                number = f"{parsed.year}{parsed.kind}{parsed.seq:06d}"
                if number not in found:
                    found.append(number)
        if found:
            seen.update(found)
            markers.append(f"page {p.number}: {', '.join(found)}")
    return tuple(markers) if len(seen) > 1 else ()


# --------------------------------------------------------------------------- #
# Field values (registry.validate_field_value)
# --------------------------------------------------------------------------- #


def validate_field_value(spec: FieldSpec, value: object, allowed: AllowedCheck) -> tuple[bool, str, str]:
    """``(ok, normalized value, reason if not ok)``. ``party_ref`` compares
    case-insensitively and stores the vocabulary spelling."""
    text = str(value).strip()
    if spec.kind == "string":
        return (True, text, "") if text else (False, text, "empty string")
    if spec.kind == "date":
        parsed = parse_date(text)
        return (True, parsed.isoformat(), "") if parsed else (False, text, f"not a parseable date: {text!r}")
    if spec.kind == "integer":
        try:
            return True, str(int(text)), ""
        except ValueError:
            return False, text, f"not an integer: {text!r}"
    if spec.kind == "enum":
        for option in spec.enum_values:
            if text.lower() == option.lower():
                return True, option, ""
        return False, text, f"{text!r} is not one of the enum values"
    if spec.kind == "party_ref":
        lowered = text.lower()
        return (True, lowered, "") if allowed("party", lowered) else (False, text, f"{text!r} is not a vocabulary party")
    if spec.kind == "custodian_ref":
        return (True, text, "") if allowed("custodian", text) else (False, text, f"{text!r} not in vocabulary custodian")
    if spec.kind == "event_date_basis_ref":
        ok = allowed("event_date_basis", text)
        return (True, text, "") if ok else (False, text, f"{text!r} not in vocabulary event_date_basis")
    return False, text, f"unknown field kind {spec.kind}"


def parse_date(text: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


# --------------------------------------------------------------------------- #
# Term and rule compilation (registry.compile_term / build_rule)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _CompiledTerm:
    text: str
    normalized_term: str
    anchor_class: str
    match_mode: MatchMode
    regex: re.Pattern[str]


@dataclass(frozen=True)
class _CompiledRule:
    """A validated definition ready to apply. ``extractors`` holds the rule's
    own extractors first and the doc-type defaults for fields the rule does
    not cover; ``fields`` are the fixed values after template substitution."""

    definition: RuleDefinition
    doc_type: DocType
    required: tuple[_CompiledTerm, ...]
    forbidden: tuple[_CompiledTerm, ...]
    fields: tuple[tuple[str, str], ...]
    extractors: tuple[tuple[str, re.Pattern[str]], ...]


def _literal_to_regex(piece: str) -> str:
    """Escape a literal; any whitespace run matches any whitespace run."""
    return r"\s+".join(re.escape(w) for w in piece.split()) if piece.strip() else re.escape(piece)


def substitute_templates(text: str, variables: dict[str, str]) -> str:
    return _TEMPLATE_RE.sub(lambda m: str(variables.get(m.group(1), m.group(0))), text)


def compile_term(
    term: RuleTerm, variables: dict[str, str], problems: list[str], where: str
) -> _CompiledTerm | None:
    """Substitute templates and compile. ``{case_no}`` is not literal: it
    matches every rendering of the case number (design section 5.6)."""
    before = len(problems)
    for name in _TEMPLATE_RE.findall(term.text):
        if name not in TEMPLATE_VARIABLES:
            problems.append(f"{where}: unknown template variable {name} in {term.text!r}")
        elif not str(variables.get(name, "")).strip():
            problems.append(f"{where}: template variable empty: {name}")
    if len(problems) > before:
        return None

    def sub_regex(token: str) -> str:
        if token == "case_no":
            rx = case_no_regex(variables["case_no"])
            if rx is None:
                problems.append(f"{where}: case_no {variables['case_no']!r} is not a recognisable case number")
                return ""
            return f"(?:{rx.pattern})"
        return re.escape(str(variables[token]))

    parts = _TEMPLATE_RE.split(term.text)  # [lit, name, lit, name, ..., lit]
    if term.match_mode is MatchMode.REGEX:
        pattern = "".join(sub_regex(p) if i % 2 else p for i, p in enumerate(parts))
        normalized = substitute_templates(term.text, variables)
    else:
        pattern = "".join(sub_regex(p) if i % 2 else _literal_to_regex(p) for i, p in enumerate(parts))
        if term.match_mode is MatchMode.LITERAL_WORD_BOUNDARY:
            pattern = rf"(?<![0-9A-Za-z]){pattern}(?![0-9A-Za-z])"
        normalized = " ".join(substitute_templates(term.text, variables).split())
    if len(problems) > before:
        return None
    if not normalized.strip():
        problems.append(f"{where}: term is empty after substitution")
        return None
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        problems.append(f"{where}: term does not compile ({exc})")
        return None
    return _CompiledTerm(term.text, normalized, term.anchor_class, term.match_mode, rx)


def compile_extractor(spec: str) -> re.Pattern[str] | None:
    """An extractor spec is a regular expression (inline flags allowed);
    group 1 is the value when present. ``None`` when it does not compile."""
    try:
        return re.compile(spec, re.IGNORECASE)
    except re.error:
        return None


def validate_rule(
    definition: RuleDefinition,
    doc_type: DocType | None,
    default_extractors: tuple[tuple[str, str], ...],
    variables: dict[str, str],
    allowed: AllowedCheck,
    min_terms: int,
    max_terms: int,
) -> tuple[_CompiledRule | None, tuple[str, ...]]:
    """Validation per CATALOGING_RULES_DESIGN section 5.5. ``doc_type`` is
    ``None`` when the registry has no such entry. Returns the compiled rule
    and the problems; the rule is ``None`` when there is any problem."""
    d = definition
    problems: list[str] = []
    where = f"rule {d.rule_id}"
    if doc_type is None:
        problems.append(f"{where}: unknown doc_type {d.doc_type}")
    elif not allowed("doc_type", d.doc_type):
        problems.append(f"{where}: doc_type {d.doc_type} not in vocabulary")

    n = len(d.required)
    if not min_terms <= n <= max_terms:
        problems.append(f"{where}: {n} required terms; allowed {min_terms}..{max_terms}")
    required: list[_CompiledTerm] = []
    for i, term in enumerate(d.required, 1):
        w = f"{where} required term {i}"
        if not allowed("match_mode", term.match_mode.value):
            problems.append(f"{w}: match_mode {term.match_mode.value} not in vocabulary")
            continue
        if not allowed("anchor_class", term.anchor_class):
            problems.append(f"{w}: anchor class {term.anchor_class!r} not in vocabulary")
            continue
        ct = compile_term(term, variables, problems, w)
        if ct:
            required.append(ct)
    forbidden: list[_CompiledTerm] = []
    for i, term in enumerate(d.forbidden, 1):
        w = f"{where} forbidden term {i}"
        if not allowed("match_mode", term.match_mode.value):
            problems.append(f"{w}: match_mode {term.match_mode.value} not in vocabulary")
            continue
        ct = compile_term(term, variables, problems, w)
        if ct:
            forbidden.append(ct)

    fields: list[tuple[str, str]] = []
    extractors: list[tuple[str, re.Pattern[str]]] = []
    rule_extractors = dict(d.extractors)
    for name, spec in d.extractors:
        if compile_extractor(spec) is None:
            problems.append(f"{where}: extractor {name} does not compile")
    if doc_type is not None:
        present = {t.anchor_class for t in required}
        for cls in doc_type.minimum_anchor_classes:
            if cls not in present:
                problems.append(f"{where}: required terms lack minimum anchor class {cls} for {d.doc_type}")
        declared = {f.name: f for f in doc_type.fields}
        for name, value in d.fields:
            spec = declared.get(name)
            if spec is None:
                problems.append(f"{where}: field {name} is not declared by {d.doc_type}")
                continue
            ok, norm, why = validate_field_value(spec, substitute_templates(value, variables), allowed)
            if ok:
                fields.append((name, norm))
            else:
                problems.append(f"{where}: field {name}: {why}")
        for name in rule_extractors:
            if name not in declared:
                problems.append(f"{where}: field {name} is not declared by {d.doc_type}")
        bound = {name for name, _ in fields}
        defaults = dict(default_extractors)
        for spec in doc_type.fields:
            if spec.required and spec.name not in bound and spec.name not in rule_extractors and spec.name not in defaults:
                problems.append(f"{where}: required field {spec.name} is neither bound nor extractable")
        for name, pattern in d.extractors:
            rx = compile_extractor(pattern)
            if rx is not None and name in declared:
                extractors.append((name, rx))
        for name, pattern in default_extractors:
            if name in declared and name not in rule_extractors and name not in bound:
                rx = compile_extractor(pattern)
                if rx is not None:
                    extractors.append((name, rx))

    if d.event_date_basis_override is not None and not allowed("event_date_basis", d.event_date_basis_override.value):
        problems.append(f"{where}: event_date_basis_override {d.event_date_basis_override.value} not in vocabulary")
    if d.privilege_class_override is not None and not allowed("privilege_class", d.privilege_class_override.value):
        problems.append(f"{where}: privilege_class_override {d.privilege_class_override.value} not in vocabulary")

    if problems or doc_type is None:
        return None, tuple(problems)
    return _CompiledRule(d, doc_type, tuple(required), tuple(forbidden), tuple(fields), tuple(extractors)), ()


# --------------------------------------------------------------------------- #
# _Evaluation (matching.evaluate_rule / _extract)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _Evaluation:
    """One compiled rule applied to one file's pages."""

    rule: _CompiledRule
    anchors: tuple[AnchorHit, ...]
    missing_terms: tuple[str, ...]
    forbidden_hit: str | None

    @property
    def matched(self) -> bool:
        return not self.missing_terms and self.forbidden_hit is None and bool(self.rule.required)


def find_term(term: _CompiledTerm, pages: tuple[_NormalizedPage, ...]) -> AnchorHit | None:
    for p in pages:
        m = term.regex.search(p.text)
        if m:
            return AnchorHit(
                term=term.text,
                normalized_term=term.normalized_term,
                page=p.number,
                line=p.line_at(m.start()),
                char_start=m.start(),
                char_end=m.end(),
                match_mode=term.match_mode,
                anchor_class=term.anchor_class,
            )
    return None


def evaluate(rule: _CompiledRule, pages: tuple[_NormalizedPage, ...]) -> _Evaluation:
    forbidden = next((t.text for t in rule.forbidden if find_term(t, pages) is not None), None)
    hits: list[AnchorHit] = []
    missing: list[str] = []
    for t in rule.required:
        h = find_term(t, pages)
        if h is None:
            missing.append(t.text)
        else:
            hits.append(h)
    return _Evaluation(rule, tuple(hits), tuple(missing), forbidden)


@dataclass(frozen=True)
class _Extraction:
    """The field set of a matched rule: fixed values plus extractor output."""

    fields: tuple[tuple[str, str], ...]
    extracted: tuple[tuple[str, str], ...]
    extractor_success: tuple[tuple[str, bool], ...]
    missing_required: tuple[str, ...]
    warnings: tuple[str, ...]


def extract(rule: _CompiledRule, pages: tuple[_NormalizedPage, ...], allowed: AllowedCheck) -> _Extraction:
    fields: dict[str, str] = dict(rule.fields)
    declared = {f.name: f for f in rule.doc_type.fields}
    extracted: list[tuple[str, str]] = []
    success: list[tuple[str, bool]] = []
    warnings: list[str] = []
    for name, rx in rule.extractors:
        if name in fields:
            continue
        raw_value: str | None = None
        for p in pages:
            m = rx.search(p.text)
            if m:
                raw_value = m.group(1) if rx.groups else m.group(0)
                break
        if raw_value is None:
            success.append((name, False))
            continue
        ok, norm, why = validate_field_value(declared[name], raw_value, allowed)
        extracted.append((name, norm if ok else raw_value))
        success.append((name, ok))
        if ok:
            fields[name] = norm
        else:
            warnings.append(f"extractor for {name} returned a suspicious value: {why}")
    missing = tuple(f.name for f in rule.doc_type.fields if f.required and f.name not in fields)
    return _Extraction(tuple(fields.items()), tuple(extracted), tuple(success), missing, tuple(warnings))


# --------------------------------------------------------------------------- #
# Loaders: the vocabulary seed (CSV) and the doc-type registry (YAML)
# --------------------------------------------------------------------------- #

VOCABULARY_COLUMNS = (
    "field_name", "value", "definition", "added_date", "deprecated", "deprecated_date", "deprecated_reason",
)


def read_vocabulary_csv(path: Path) -> list[dict[str, str]]:
    """Rows of the seed sheet as ``{column: text}``; raises ``OSError``."""
    with open(path, encoding="utf-8", newline="") as fh:
        return [{c: str(r.get(c) or "").strip() for c in VOCABULARY_COLUMNS} for r in csv.DictReader(fh)]


def seed_values(rows: list[dict[str, str]]) -> dict[str, set[str]]:
    """Non-deprecated values per dimension."""
    out: dict[str, set[str]] = {}
    for r in rows:
        if r["deprecated"].upper() == "TRUE":
            continue
        if r["field_name"] and r["value"]:
            out.setdefault(r["field_name"], set()).add(r["value"])
    return out


@dataclass(frozen=True)
class _DocTypeEntry:
    """A registry entry plus what the contract's ``DocType`` does not carry:
    the doc-type's default extractors, keyed by field."""

    doc_type: DocType
    default_extractors: tuple[tuple[str, str], ...] = ()


def load_doc_types(directory: Path, vocabulary: dict[str, set[str]]) -> tuple[dict[str, _DocTypeEntry], tuple[str, ...]]:
    """Load ``<directory>/*.yaml``. Returns ``(entries, problems)``; with any
    problem the entries are empty (all or nothing). Raises ``OSError`` when
    the directory cannot be read."""
    import yaml

    problems: list[str] = []
    raw: dict[str, dict] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            problems.append(f"{path.name}: not valid YAML ({exc})")
            continue
        name = data.get("doc_type")
        if not name:
            problems.append(f"{path.name}: missing doc_type")
            continue
        if name in raw:
            problems.append(f"{path.name}: duplicate doc_type {name}")
            continue
        raw[name] = data

    def has(dimension: str, value: str) -> bool:
        return value in vocabulary.get(dimension, set())

    def resolve_enum(doc: str, fld: str, seen: tuple[tuple[str, str], ...]) -> list[str] | None:
        spec = (raw.get(doc, {}).get("fields") or {}).get(fld)
        if not spec or spec.get("kind") != "enum":
            return None
        if "enum_values" in spec:
            return [str(v) for v in spec["enum_values"]]
        ref = spec.get("enum_ref")
        if not ref or (doc, fld) in seen or "." not in str(ref):
            return None
        d2, f2 = str(ref).split(".", 1)
        return resolve_enum(d2, f2, seen + ((doc, fld),))

    entries: dict[str, _DocTypeEntry] = {}
    for name, data in raw.items():
        where = f"doc_type {name}"
        if not has("doc_type", name):
            problems.append(f"{where}: not in vocabulary doc_type")
        family = str(data.get("document_family") or "")
        if not has("document_family", family):
            problems.append(f"{where}: document_family {family!r} not in vocabulary")
        fields: list[FieldSpec] = []
        for fname, fspec in (data.get("fields") or {}).items():
            fspec = fspec or {}
            kind = str(fspec.get("kind", ""))
            if kind not in FIELD_KINDS:
                problems.append(f"{where}: field {fname} has unknown kind {kind!r}")
                continue
            enum_values: tuple[str, ...] = ()
            if kind == "enum":
                resolved = resolve_enum(name, fname, ())
                if resolved is None:
                    problems.append(
                        f"{where}: field {fname} enum has no values and enum_ref "
                        f"{fspec.get('enum_ref')!r} does not resolve to an enum field"
                    )
                else:
                    enum_values = tuple(resolved)
            fields.append(FieldSpec(fname, kind, bool(fspec.get("required", False)), enum_values, str(fspec.get("privacy", ""))))
        anchors = tuple(str(a) for a in (data.get("minimum_anchor_classes") or []))
        for a in anchors:
            if not has("anchor_class", a):
                problems.append(f"{where}: minimum anchor class {a!r} not in vocabulary")
        ced = data.get("canonical_event_date") or {}
        basis_text = str(ced.get("basis") or "unknown")
        if not has("event_date_basis", basis_text):
            problems.append(f"{where}: event date basis {basis_text!r} not in vocabulary")
        try:
            basis = EventDateBasis(basis_text)
        except ValueError:
            problems.append(f"{where}: event date basis {basis_text!r} is not a known basis")
            basis = EventDateBasis.UNKNOWN
        event_field = ced.get("field") or None
        if event_field and event_field not in {f.name for f in fields}:
            problems.append(f"{where}: canonical_event_date field {event_field!r} is not a declared field")
        priv_text = str(data.get("default_privilege_class") or PrivilegeClass.NONE.value)
        if not has("privilege_class", priv_text):
            problems.append(f"{where}: privilege class {priv_text!r} not in vocabulary")
        try:
            privilege = PrivilegeClass(priv_text)
        except ValueError:
            problems.append(f"{where}: privilege class {priv_text!r} is not a known class")
            privilege = PrivilegeClass.NONE
        extractors: list[tuple[str, str]] = []
        for fname, ex in (data.get("default_extractors") or {}).items():
            spec = _extractor_spec(ex or {})
            if compile_extractor(spec) is None:
                problems.append(f"{where}: default extractor {fname} does not compile")
            extractors.append((fname, spec))
        explicit = data.get("high_risk")
        high_risk = bool(explicit) if explicit is not None else (name in HIGH_RISK_DOC_TYPES or privilege is not PrivilegeClass.NONE)
        entries[name] = _DocTypeEntry(
            DocType(
                name=name,
                family=family,
                fields=tuple(fields),
                minimum_anchor_classes=anchors,
                event_date_field=str(event_field) if event_field else None,
                event_date_basis=basis,
                default_privilege_class=privilege,
                subgroup_axes=tuple(str(a) for a in (data.get("subgroup_axes") or [])),
                high_risk=high_risk,
            ),
            tuple(extractors),
        )
    if problems:
        return {}, tuple(problems)
    return entries, ()


def _extractor_spec(ex: dict) -> str:
    """``{pattern, flags}`` from the YAML as one spec string with inline flags."""
    flags = "".join(
        _FLAG_NAMES[part.upper()]
        for part in re.split(r"[|,\s]+", str(ex.get("flags") or ""))
        if part and part.upper() in _FLAG_NAMES
    )
    pattern = str(ex.get("pattern") or "")
    return f"(?{flags})" + pattern if flags else pattern


# --------------------------------------------------------------------------- #
# Serialisation helpers and the shared schema
# --------------------------------------------------------------------------- #


def other_dates(
    specs: dict[str, FieldSpec], event_field: str | None, fields: dict[str, str]
) -> tuple[tuple[EventDateBasis, date], ...]:
    """Every date field other than the event date. The registry declares a
    basis only for the event date, so these are ``UNKNOWN``; the field name in
    ``fields`` still says what each one is."""
    found = []
    for name, value in fields.items():
        spec = specs.get(name)
        if spec is None or spec.kind != "date" or name == event_field:
            continue
        parsed = parse_date(value)
        if parsed:
            found.append((EventDateBasis.UNKNOWN, parsed))
    return tuple(found)


def dump_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def load_pairs(text: str) -> tuple[tuple[str, str], ...]:
    return tuple((str(k), str(v)) for k, v in json.loads(text or "[]"))


def load_flags(text: str) -> tuple[tuple[str, bool], ...]:
    return tuple((str(k), bool(v)) for k, v in json.loads(text or "[]"))


def load_strings(text: str) -> tuple[str, ...]:
    return tuple(str(s) for s in json.loads(text or "[]"))


def dump_anchors(anchors: tuple[AnchorHit, ...]) -> str:
    return dump_json([
        {
            "term": a.term, "normalized_term": a.normalized_term, "page": a.page, "line": a.line,
            "char_start": a.char_start, "char_end": a.char_end, "match_mode": a.match_mode.value,
            "anchor_class": a.anchor_class,
        }
        for a in anchors
    ])


def load_anchors(text: str) -> tuple[AnchorHit, ...]:
    return tuple(
        AnchorHit(
            term=a["term"], normalized_term=a["normalized_term"], page=int(a["page"]), line=int(a["line"]),
            char_start=int(a["char_start"]), char_end=int(a["char_end"]), match_mode=MatchMode(a["match_mode"]),
            anchor_class=a["anchor_class"],
        )
        for a in json.loads(text or "[]")
    )


def dump_definition(d: RuleDefinition) -> str:
    def term(t: RuleTerm) -> dict:
        return {"text": t.text, "anchor_class": t.anchor_class, "match_mode": t.match_mode.value}

    return dump_json({
        "rule_id": d.rule_id,
        "doc_type": d.doc_type,
        "required": [term(t) for t in d.required],
        "forbidden": [term(t) for t in d.forbidden],
        "fields": list(d.fields),
        "extractors": list(d.extractors),
        "event_date_basis_override": d.event_date_basis_override.value if d.event_date_basis_override else None,
        "privilege_class_override": d.privilege_class_override.value if d.privilege_class_override else None,
        "notes": d.notes,
        "test_examples": list(d.test_examples),
        "known_non_matches": list(d.known_non_matches),
    })


def load_definition(text: str) -> RuleDefinition:
    data = json.loads(text)

    def term(t: dict) -> RuleTerm:
        return RuleTerm(str(t["text"]), str(t.get("anchor_class", "")), MatchMode(t["match_mode"]))

    basis = data.get("event_date_basis_override")
    privilege = data.get("privilege_class_override")
    return RuleDefinition(
        rule_id=str(data["rule_id"]),
        doc_type=str(data["doc_type"]),
        required=tuple(term(t) for t in data.get("required", [])),
        forbidden=tuple(term(t) for t in data.get("forbidden", [])),
        fields=tuple((str(k), str(v)) for k, v in data.get("fields", [])),
        extractors=tuple((str(k), str(v)) for k, v in data.get("extractors", [])),
        event_date_basis_override=EventDateBasis(basis) if basis else None,
        privilege_class_override=PrivilegeClass(privilege) if privilege else None,
        notes=str(data.get("notes", "")),
        test_examples=tuple(str(s) for s in data.get("test_examples", [])),
        known_non_matches=tuple(str(s) for s in data.get("known_non_matches", [])),
    )


def unknown_doc_type() -> DocType:
    """The sentinel, for proposals that name no real type when the registry
    (unexpectedly) lacks an ``unknown_pending_review`` entry."""
    return DocType(
        name=UNKNOWN_PENDING_REVIEW,
        family="unknown",
        fields=(),
        minimum_anchor_classes=(),
        event_date_field=None,
        event_date_basis=EventDateBasis.UNKNOWN,
        default_privilege_class=PrivilegeClass.NONE,
        subgroup_axes=(),
        high_risk=False,
    )


#: Tables shared by the rule library, classifier and proposal review. Every
#: class runs it (``CREATE TABLE IF NOT EXISTS``) so construction order does
#: not matter.
CATALOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_vocabulary (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id           INTEGER NOT NULL,
    field_name        TEXT    NOT NULL,
    value             TEXT    NOT NULL,
    definition        TEXT    NOT NULL DEFAULT '',
    added_date        TEXT,
    added_by          TEXT    NOT NULL DEFAULT '',
    deprecated        INTEGER NOT NULL DEFAULT 0,
    deprecated_date   TEXT,
    deprecated_by     TEXT    NOT NULL DEFAULT '',
    deprecated_reason TEXT    NOT NULL DEFAULT '',
    UNIQUE (case_id, field_name, value)
);
CREATE TABLE IF NOT EXISTS catalog_rules (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id         INTEGER NOT NULL,
    rule_id         TEXT    NOT NULL,
    version         INTEGER NOT NULL,
    status          TEXT    NOT NULL,
    definition_json TEXT    NOT NULL,
    created_at      TEXT    NOT NULL,
    created_by      TEXT    NOT NULL,
    modified_at     TEXT,
    modified_by     TEXT    NOT NULL DEFAULT '',
    retired_at      TEXT,
    retired_reason  TEXT    NOT NULL DEFAULT '',
    UNIQUE (case_id, rule_id, version)
);
CREATE TABLE IF NOT EXISTS catalog_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id           INTEGER NOT NULL,
    started_at        TEXT    NOT NULL,
    finished_at       TEXT,
    status            TEXT    NOT NULL,
    cursor            INTEGER NOT NULL DEFAULT 0,
    file_ids_json     TEXT    NOT NULL,
    skipped_json      TEXT    NOT NULL DEFAULT '[]',
    paused_at_file_id TEXT
);
CREATE TABLE IF NOT EXISTS catalog_proposals (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id                INTEGER NOT NULL,
    file_id                TEXT    NOT NULL,
    run_id                 TEXT    NOT NULL,
    proposed_at            TEXT    NOT NULL,
    match_status           TEXT    NOT NULL,
    rule_id                TEXT,
    rule_version           INTEGER,
    rule_status            TEXT,
    conflicting_rule_ids   TEXT    NOT NULL DEFAULT '[]',
    doc_type               TEXT    NOT NULL,
    document_family        TEXT    NOT NULL,
    proposed_fields        TEXT    NOT NULL DEFAULT '[]',
    extracted_fields       TEXT    NOT NULL DEFAULT '[]',
    extractor_success      TEXT    NOT NULL DEFAULT '[]',
    event_date             TEXT,
    event_date_basis       TEXT    NOT NULL,
    privilege_class        TEXT    NOT NULL,
    ocr_quality_status     TEXT    NOT NULL,
    needs_reocr            INTEGER NOT NULL,
    ocr_char_count         INTEGER,
    ocr_chars_per_page_avg REAL,
    source_context         TEXT    NOT NULL,
    matched_anchors        TEXT    NOT NULL DEFAULT '[]',
    possible_combined_pdf  INTEGER NOT NULL DEFAULT 0,
    review_warnings        TEXT    NOT NULL DEFAULT '[]',
    cluster_id             TEXT    NOT NULL DEFAULT '',
    subgroup_key           TEXT    NOT NULL DEFAULT '',
    review_status          TEXT    NOT NULL,
    reviewed_by            TEXT    NOT NULL DEFAULT '',
    reviewed_at            TEXT,
    review_notes           TEXT    NOT NULL DEFAULT '',
    promoted_to_doc_id     TEXT
);
CREATE TABLE IF NOT EXISTS catalog_inventory (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id                   INTEGER NOT NULL,
    parent_file_id            TEXT    NOT NULL,
    parent_doc_id             TEXT,
    page_range                TEXT    NOT NULL DEFAULT '',
    split_status              TEXT    NOT NULL,
    doc_type                  TEXT    NOT NULL,
    document_family           TEXT    NOT NULL,
    event_date                TEXT,
    event_date_basis          TEXT    NOT NULL,
    secondary_dates           TEXT    NOT NULL DEFAULT '[]',
    custodian                 TEXT    NOT NULL DEFAULT '',
    fields                    TEXT    NOT NULL DEFAULT '[]',
    content_hash              TEXT    NOT NULL,
    document_family_id        TEXT    NOT NULL DEFAULT '',
    canonical                 INTEGER NOT NULL DEFAULT 1,
    privilege_class           TEXT    NOT NULL,
    issue_tags                TEXT    NOT NULL DEFAULT '[]',
    excerpt_of_doc_id         TEXT,
    status                    TEXT    NOT NULL,
    last_modified             TEXT    NOT NULL,
    modified_by               TEXT    NOT NULL,
    promoted_from_proposal_id TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS catalog_decision_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id      INTEGER NOT NULL,
    logged_at    TEXT    NOT NULL,
    subject_id   TEXT    NOT NULL,
    action       TEXT    NOT NULL,
    from_value   TEXT    NOT NULL DEFAULT '',
    to_value     TEXT    NOT NULL DEFAULT '',
    reason       TEXT    NOT NULL DEFAULT '',
    actor        TEXT    NOT NULL DEFAULT '',
    rule_id      TEXT    NOT NULL DEFAULT '',
    rule_version INTEGER
);
"""


def format_id(prefix: str, row_id: int, width: int) -> str:
    return f"{prefix}{row_id:0{width}d}"


def parse_id(text: str, prefix: str) -> int | None:
    if not text.startswith(prefix) or not text[len(prefix):].isdigit():
        return None
    return int(text[len(prefix):])


def now() -> datetime:
    return datetime.now(timezone.utc)


def insert_decision(
    db: sqlite3.Connection,
    case_id: int,
    subject_id: str,
    action: LogAction,
    from_value: str,
    to_value: str,
    reason: str,
    actor: str,
    rule_id: str = "",
    rule_version: int | None = None,
    *,
    commit: bool = True,
) -> None:
    """Append one ``Decision_Log`` row. Privileged content is never logged,
    only ids and classes; callers pass values, never document text.

    With ``commit=False``, the caller owns the surrounding transaction.
    """
    try:
        with db if commit else nullcontext():
            db.execute(
                "INSERT INTO catalog_decision_log"
                " (case_id, logged_at, subject_id, action, from_value, to_value, reason, actor, rule_id, rule_version)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (case_id, now().isoformat(), subject_id, action.value, from_value, to_value, reason, actor, rule_id, rule_version),
            )
    except sqlite3.Error as exc:
        raise StorageError(str(exc)) from exc


def allowed_check(values: dict[str, set[str]]) -> AllowedCheck:
    """An ``AllowedCheck`` over a snapshot of non-deprecated values."""
    return lambda field_name, value: value in values.get(field_name, set())


def default_extractors_of(registry: object, doc_type: str) -> tuple[tuple[str, str], ...]:
    """The doc-type's default extractors when the registry carries them (the
    contract's ``DocType`` does not); none for any other registry."""
    getter = getattr(registry, "_default_extractors", None)
    if getter is None:
        return ()
    try:
        return tuple(getter(doc_type))
    except Exception:  # noqa: BLE001 - a registry that cannot load has no defaults; the checklist reports it
        return ()
