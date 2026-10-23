"""Layers 1-3 loaders for the cataloging classifier: Vocabulary, Doc-Type Registry, Rule Library.

Everything here is READ-ONLY toward the human-authored files. The classifier never
creates or edits a registry entry or a rule (CLAUDE.md hard rules 6 and 7). Any
validation failure is a clear startup error; the classifier does not run with a
partially loaded library (RULES_DESIGN section 5.5).
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

from app import catalog_config as cfg
from app.caseno import case_no_regex
from app.models import Settings, TEMPLATE_VARIABLES

FIELD_KINDS = ("string", "date", "integer", "enum", "party_ref", "custodian_ref", "event_date_basis_ref")
RULE_STATUSES = ("draft", "active", "retired")
_TEMPLATE_RE = re.compile(r"\{([a-z_]+)\}")      # {case_no}; regex quantifiers like {0,40} contain no letters
_RULE_FILE_RE = re.compile(r"^(?P<rule_id>[A-Z0-9_]+)\.v(?P<version>\d+)\.yaml$")
_FLAG_NAMES = {"IGNORECASE": re.IGNORECASE, "DOTALL": re.DOTALL, "MULTILINE": re.MULTILINE}


class CatalogLoadError(Exception):
    """One or more validation failures. `errors` lists every one, not just the first."""

    def __init__(self, errors: List[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


# --------------------------------------------------------------------------- #
# Layer 1: Vocabulary
# --------------------------------------------------------------------------- #

class Vocabulary:
    """Controlled values per dimension. Deprecated values are not accepted on new writes."""

    def __init__(self, values: Dict[str, set], source: str = ""):
        self.values = values
        self.source = source

    @classmethod
    def from_rows(cls, rows: Iterable[Dict[str, Any]], source: str = "") -> "Vocabulary":
        values: Dict[str, set] = {}
        for r in rows:
            if str(r.get("deprecated", "")).strip().upper() == "TRUE":
                continue
            field_name, value = str(r.get("field_name", "")).strip(), str(r.get("value", "")).strip()
            if field_name and value:
                values.setdefault(field_name, set()).add(value)
        return cls(values, source)

    @classmethod
    def from_csv(cls, path: Path) -> "Vocabulary":
        with open(path, encoding="utf-8", newline="") as fh:
            return cls.from_rows(csv.DictReader(fh), source=str(path))

    def has(self, field_name: str, value: str) -> bool:
        return value in self.values.get(field_name, set())

    def party(self, value: str) -> Optional[str]:
        v = str(value).strip().lower()
        return v if self.has("party", v) else None


# --------------------------------------------------------------------------- #
# Layer 2: Doc-type registry
# --------------------------------------------------------------------------- #

@dataclass
class FieldSpec:
    kind: str
    required: bool = False
    enum_values: Optional[List[str]] = None
    privacy: str = ""


@dataclass
class DocType:
    name: str
    family: str
    fields: Dict[str, FieldSpec]
    minimum_anchor_classes: List[str]
    event_date_field: Optional[str]
    event_date_basis: str
    default_extractors: Dict[str, Dict[str, str]]
    default_privilege_class: str
    subgroup_axes: List[str]


class Registry:
    def __init__(self, doc_types: Dict[str, DocType], path: str = ""):
        self.doc_types = doc_types
        self.path = path

    def __len__(self) -> int:
        return len(self.doc_types)

    def get(self, name: str) -> Optional[DocType]:
        return self.doc_types.get(name)


def load_registry(directory: Path, vocab: Vocabulary) -> Registry:
    """Load app/doc_types/*.yaml. Rejects with every error named; never partial."""
    errors: List[str] = []
    raw: Dict[str, dict] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            errors.append(f"{path.name}: not valid YAML ({exc})")
            continue
        name = data.get("doc_type")
        if not name:
            errors.append(f"{path.name}: missing doc_type")
            continue
        if name in raw:
            errors.append(f"{path.name}: duplicate doc_type {name}")
            continue
        raw[name] = data

    def resolve_enum(doc: str, fld: str, seen: Tuple[str, ...]) -> Optional[List[str]]:
        spec = (raw.get(doc, {}).get("fields") or {}).get(fld)
        if not spec or spec.get("kind") != "enum":
            return None
        if "enum_values" in spec:
            return list(spec["enum_values"])
        ref = spec.get("enum_ref")
        if not ref or (doc, fld) in seen or "." not in str(ref):
            return None
        d2, f2 = str(ref).split(".", 1)
        return resolve_enum(d2, f2, seen + ((doc, fld),))

    doc_types: Dict[str, DocType] = {}
    for name, data in raw.items():
        where = f"doc_type {name}"
        if not vocab.has("doc_type", name):
            errors.append(f"{where}: not in Vocabulary doc_type")
        family = data.get("document_family", "")
        if not vocab.has("document_family", family):
            errors.append(f"{where}: document_family {family!r} not in Vocabulary")
        fields: Dict[str, FieldSpec] = {}
        for fname, fspec in (data.get("fields") or {}).items():
            kind = fspec.get("kind", "")
            if kind not in FIELD_KINDS:
                errors.append(f"{where}: field {fname} has unknown kind {kind!r}")
                continue
            enum_values = None
            if kind == "enum":
                enum_values = resolve_enum(name, fname, ())
                if enum_values is None:
                    errors.append(f"{where}: field {fname} enum has no values and enum_ref "
                                  f"{fspec.get('enum_ref')!r} does not resolve to an enum field")
            fields[fname] = FieldSpec(kind, bool(fspec.get("required", False)), enum_values,
                                      str(fspec.get("privacy", "")))
        anchors = list(data.get("minimum_anchor_classes") or [])
        for a in anchors:
            if not vocab.has("anchor_class", a):
                errors.append(f"{where}: minimum anchor class {a!r} not in Vocabulary")
        ced = data.get("canonical_event_date") or {}
        basis = str(ced.get("basis", "unknown"))
        if not vocab.has("event_date_basis", basis):
            errors.append(f"{where}: event date basis {basis!r} not in Vocabulary")
        ef = ced.get("field")
        if ef and ef not in fields:
            errors.append(f"{where}: canonical_event_date field {ef!r} is not a declared field")
        priv = str(data.get("default_privilege_class", cfg.NO_PRIVILEGE))
        if not vocab.has("privilege_class", priv):
            errors.append(f"{where}: privilege class {priv!r} not in Vocabulary")
        doc_types[name] = DocType(
            name, family, fields, anchors, ef, basis,
            {k: dict(v) for k, v in (data.get("default_extractors") or {}).items()},
            priv, list(data.get("subgroup_axes") or []))
    if errors:
        raise CatalogLoadError(errors)
    return Registry(doc_types, str(directory))


# --------------------------------------------------------------------------- #
# Value validation (field kinds)
# --------------------------------------------------------------------------- #

_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y")


def validate_field_value(spec: FieldSpec, value: Any, vocab: Vocabulary) -> Tuple[bool, Any, str]:
    """(ok, normalized value, reason-if-not-ok). party_ref compares case-insensitively and
    stores the vocabulary's lower_snake_case form (RULES_DESIGN section 4.6)."""
    text = str(value).strip()
    if spec.kind == "string":
        return (bool(text), text, "empty string") if not text else (True, text, "")
    if spec.kind == "date":
        for fmt in _DATE_FORMATS:
            try:
                return True, datetime.strptime(text, fmt).date().isoformat(), ""
            except ValueError:
                continue
        return False, text, f"not a parseable date: {text!r}"
    if spec.kind == "integer":
        try:
            return True, int(text), ""
        except ValueError:
            return False, text, f"not an integer: {text!r}"
    if spec.kind == "enum":
        for allowed in spec.enum_values or []:
            if text.lower() == str(allowed).lower():
                return True, allowed, ""
        return False, text, f"{text!r} is not one of the enum values"
    if spec.kind == "party_ref":
        p = vocab.party(text)
        return (True, p, "") if p else (False, text, f"{text!r} is not a Vocabulary party value")
    if spec.kind == "custodian_ref":
        return (True, text, "") if vocab.has("custodian", text) else (False, text, f"{text!r} not in Vocabulary custodian")
    if spec.kind == "event_date_basis_ref":
        return (True, text, "") if vocab.has("event_date_basis", text) else (False, text, f"{text!r} not in Vocabulary event_date_basis")
    return False, text, f"unknown field kind {spec.kind}"


# --------------------------------------------------------------------------- #
# Layer 3: Rule library
# --------------------------------------------------------------------------- #

def parse_flags(text: str) -> int:
    flags = 0
    for part in re.split(r"[|,\s]+", text or ""):
        if part:
            if part.upper() not in _FLAG_NAMES:
                raise ValueError(f"unknown regex flag {part!r}")
            flags |= _FLAG_NAMES[part.upper()]
    return flags


@dataclass
class CompiledTerm:
    text: str                  # as authored
    normalized_term: str       # after template substitution
    anchor_class: str          # "" for forbidden terms
    match_mode: str
    regex: "re.Pattern"


@dataclass
class Rule:
    rule_id: str
    version: int
    status: str
    doc_type: str
    required: List[CompiledTerm]
    forbidden: List[CompiledTerm]
    fields: Dict[str, Any]
    extractors: Dict[str, Dict[str, str]]
    event_date_basis_override: str = ""
    privilege_class_override: str = ""
    notes: str = ""
    path: str = ""


def _literal_to_regex(piece: str) -> str:
    """Escape a literal; any whitespace run matches any whitespace run (text is whitespace-normalized)."""
    return r"\s+".join(re.escape(w) for w in piece.split()) if piece.strip() else re.escape(piece)


def compile_term(text: str, mode: str, anchor_class: str, settings: Settings,
                 errors: List[str], where: str) -> Optional[CompiledTerm]:
    """Substitute templates and compile. `{case_no}` is not literal: it matches every
    rendering of the case number (RULES_DESIGN section 5.6, app/caseno.py)."""
    variables = settings.template_variables()
    names = _TEMPLATE_RE.findall(text)
    for n in names:
        if n not in TEMPLATE_VARIABLES:
            errors.append(f"{where}: unresolvable template {{{n}}}")
        elif not str(variables.get(n, "")).strip():
            errors.append(f"{where}: template variable {{{n}}} is empty in Settings")
    if any(e.startswith(where) for e in errors):
        return None

    def sub_regex(token: str) -> str:
        if token == "case_no":
            rx = case_no_regex(variables["case_no"])
            if rx is None:
                errors.append(f"{where}: Settings case_no {variables['case_no']!r} is not a recognizable case number")
                return ""
            return f"(?:{rx.pattern})"
        return re.escape(str(variables[token]))

    parts = _TEMPLATE_RE.split(text)          # [lit, name, lit, name, ..., lit]
    if mode == "regex":
        pattern = "".join(sub_regex(p) if i % 2 else p for i, p in enumerate(parts))
        normalized = _TEMPLATE_RE.sub(lambda m: str(variables[m.group(1)]), text)
    else:
        pattern = "".join(sub_regex(p) if i % 2 else _literal_to_regex(p) for i, p in enumerate(parts))
        if mode == "literal_word_boundary":
            pattern = rf"(?<![0-9A-Za-z]){pattern}(?![0-9A-Za-z])"
        normalized = " ".join(_TEMPLATE_RE.sub(lambda m: str(variables[m.group(1)]), text).split())
    if any(e.startswith(where) for e in errors):
        return None
    if not normalized.strip():
        errors.append(f"{where}: term is empty after substitution")
        return None
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        errors.append(f"{where}: term does not compile ({exc})")
        return None
    return CompiledTerm(text, normalized, anchor_class, mode, rx)


def substitute_field_value(value: Any, settings: Settings) -> Any:
    """Literal template substitution in a static field binding (e.g. case_no: "{case_no}")."""
    if not isinstance(value, str):
        return value
    variables = settings.template_variables()
    return _TEMPLATE_RE.sub(lambda m: str(variables.get(m.group(1), m.group(0))), value)


def build_rule(data: dict, path: Path, registry: Registry, vocab: Vocabulary,
               settings: Settings, errors: List[str]) -> Optional[Rule]:
    rid = str(data.get("rule_id", ""))
    where = f"rule {rid or path.name}"
    before = len(errors)
    status = str(data.get("rule_status", ""))
    if status not in RULE_STATUSES:
        errors.append(f"{where}: rule_status {status!r} must be one of {RULE_STATUSES}")
    doc_type = str(data.get("doc_type", ""))
    dt = registry.get(doc_type)
    if not vocab.has("doc_type", doc_type):
        errors.append(f"{where}: doc_type {doc_type!r} not in Vocabulary")
    elif dt is None:
        errors.append(f"{where}: doc_type {doc_type!r} has no registry entry")

    required_raw = data.get("required_terms") or []
    if not (cfg.MIN_REQUIRED_TERMS <= len(required_raw) <= cfg.MAX_REQUIRED_TERMS):
        errors.append(f"{where}: required_terms must have {cfg.MIN_REQUIRED_TERMS}-{cfg.MAX_REQUIRED_TERMS} "
                      f"entries, found {len(required_raw)}")
    required: List[CompiledTerm] = []
    for i, t in enumerate(required_raw, 1):
        mode = t.get("match_mode", cfg.DEFAULT_MATCH_MODE)
        ac = str(t.get("anchor_class", ""))
        w = f"{where} required term {i}"
        if mode not in cfg.MATCH_MODES or not vocab.has("match_mode", mode):
            errors.append(f"{w}: match_mode {mode!r} is not valid")
            continue
        if not vocab.has("anchor_class", ac):
            errors.append(f"{w}: anchor_class {ac!r} not in Vocabulary")
            continue
        ct = compile_term(str(t.get("term", "")), mode, ac, settings, errors, w)
        if ct:
            required.append(ct)
    forbidden: List[CompiledTerm] = []
    for i, t in enumerate(data.get("forbidden_terms") or [], 1):
        mode = t.get("match_mode", cfg.DEFAULT_MATCH_MODE)
        w = f"{where} forbidden term {i}"
        if mode not in cfg.MATCH_MODES:
            errors.append(f"{w}: match_mode {mode!r} is not valid")
            continue
        ct = compile_term(str(t.get("term", "")), mode, "", settings, errors, w)
        if ct:
            forbidden.append(ct)

    fields: Dict[str, Any] = {}
    extractors = {k: dict(v) for k, v in (data.get("extractors") or {}).items()}
    if dt is not None:
        present = {t.anchor_class for t in required}
        for cls in dt.minimum_anchor_classes:
            if cls not in present:
                errors.append(f"{where}: required_terms lack minimum anchor class {cls!r} for {doc_type}")
        for fname, fval in (data.get("fields") or {}).items():
            spec = dt.fields.get(fname)
            if spec is None:
                errors.append(f"{where}: field {fname!r} is not declared by {doc_type}")
                continue
            ok, norm, why = validate_field_value(spec, substitute_field_value(fval, settings), vocab)
            if not ok:
                errors.append(f"{where}: field {fname}: {why}")
            else:
                fields[fname] = norm
        for fname, spec in dt.fields.items():
            if spec.required and fname not in fields and fname not in extractors \
                    and fname not in dt.default_extractors:
                errors.append(f"{where}: required field {fname!r} is neither bound nor extractable")
    for fname, ex in extractors.items():
        try:
            re.compile(ex.get("pattern", ""), parse_flags(ex.get("flags", "")))
        except (re.error, ValueError) as exc:
            errors.append(f"{where}: extractor {fname} does not compile ({exc})")

    basis = str(data.get("event_date_basis_override", "") or "")
    if basis and not vocab.has("event_date_basis", basis):
        errors.append(f"{where}: event_date_basis_override {basis!r} not in Vocabulary")
    priv = str(data.get("privilege_class_override", "") or "")
    if priv and not vocab.has("privilege_class", priv):
        errors.append(f"{where}: privilege_class_override {priv!r} not in Vocabulary")

    if len(errors) > before:
        return None
    return Rule(rid, int(data.get("version", 0)), status, doc_type, required, forbidden, fields,
                extractors, basis, priv, str(data.get("notes", "") or ""), str(path))


@dataclass
class RuleLibrary:
    rules: List[Rule] = field(default_factory=list)       # active only
    skipped: List[Tuple[str, str]] = field(default_factory=list)   # (rule_id, why) draft/retired/superseded
    directory: str = ""


def load_rules(rules_dir: Path, registry: Registry, vocab: Vocabulary, settings: Settings) -> RuleLibrary:
    """Load `<rule_id>.v<n>.yaml`. The highest version per rule_id is current; only
    `rule_status: active` rules classify (SCANNER section 11). Raises CatalogLoadError."""
    errors: List[str] = []
    latest: Dict[str, Tuple[int, Path]] = {}
    skipped: List[Tuple[str, str]] = []
    rules_dir = Path(rules_dir)
    for path in sorted(rules_dir.glob("*.yaml")) if rules_dir.is_dir() else []:
        m = _RULE_FILE_RE.match(path.name)
        if not m:
            errors.append(f"{path.name}: rule files must be named <RULE_ID>.v<n>.yaml")
            continue
        rid, ver = m.group("rule_id"), int(m.group("version"))
        if rid in latest and latest[rid][0] > ver:
            skipped.append((rid, f"superseded by v{latest[rid][0]}"))
            continue
        if rid in latest:
            skipped.append((rid, f"superseded by v{ver}"))
        latest[rid] = (ver, path)
    rules: List[Rule] = []
    for rid, (ver, path) in sorted(latest.items()):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            errors.append(f"{path.name}: not valid YAML ({exc})")
            continue
        if data.get("rule_id") != rid or int(data.get("version", -1)) != ver:
            errors.append(f"{path.name}: rule_id/version inside the file do not match the file name")
            continue
        if data.get("rule_status") != "active":
            skipped.append((rid, f"rule_status {data.get('rule_status')!r}"))
            continue
        rule = build_rule(data, path, registry, vocab, settings, errors)
        if rule:
            rules.append(rule)
    if errors:
        raise CatalogLoadError(errors)
    return RuleLibrary(rules, skipped, str(rules_dir))


def load_rule_file(path: Path, registry: Registry, vocab: Vocabulary, settings: Settings) -> Rule:
    """Load one rule regardless of status, for dry-runs (SCANNER section 12)."""
    errors: List[str] = []
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    rule = build_rule(data, Path(path), registry, vocab, settings, errors)
    if errors:
        raise CatalogLoadError(errors)
    assert rule is not None
    return rule
