"""NC case-number forms: one canonical form, every variant on demand.

Canonical (spec-gate Q2, decided 2026-10-04): ``20CVD006144-590`` --
2-digit year, case-type letters, 6-digit zero-padded sequence, ``-`` county code.
The same case also appears as ``20-CVD-6144``, ``20-CVD-006144-590``, ``20 CVD 006144``
and so on. Stored values use the canonical form; searches and rule anchors match
every variant.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

# year, type letters, sequence, optional 3-digit county code; any of space/hyphen between parts
_PARSE_RE = re.compile(
    r"^\s*(\d{2})[\s-]*([A-Za-z]{1,4})[\s-]*(\d{1,6})(?:[\s-]*(\d{3}))?\s*$")

_SEPARATORS = ("", "-", " ")


@dataclass(frozen=True)
class CaseNo:
    year: str
    kind: str          # upper-case type letters, e.g. CVD
    seq: int
    county: str = ""   # 3-digit county code, or ""

    def render(self, sep: str = "", pad: bool = True, with_county: bool = True) -> str:
        seq = f"{self.seq:06d}" if pad else str(self.seq)
        out = f"{self.year}{sep}{self.kind}{sep}{seq}"
        if with_county and self.county:
            out += f"-{self.county}"
        return out


def parse_case_no(text: str) -> Optional[CaseNo]:
    """Parse any accepted rendering; None if it is not a case number."""
    m = _PARSE_RE.match(text or "")
    if not m:
        return None
    year, kind, seq, county = m.groups()
    return CaseNo(year, kind.upper(), int(seq), county or "")


def normalize_case_no(text: str) -> str:
    """The canonical form (e.g. ``20CVD006144-590``); unparseable input is returned stripped."""
    parsed = parse_case_no(text)
    return parsed.render() if parsed else (text or "").strip()


def case_no_variants(text: str) -> List[str]:
    """Every rendering of the case number, canonical form first. Unparseable input
    comes back as a single-item list so callers can search for it as typed."""
    parsed = parse_case_no(text)
    if not parsed:
        stripped = (text or "").strip()
        return [stripped] if stripped else []
    out: List[str] = []
    for with_county in ((True, False) if parsed.county else (False,)):
        for pad in (True, False):
            for sep in _SEPARATORS:
                v = parsed.render(sep, pad, with_county)
                if v not in out:
                    out.append(v)
    return out


def case_no_regex(text: str) -> Optional[re.Pattern]:
    """Compiled regex matching any variant of the case number in free text
    (case-insensitive, word-bounded). None if `text` is not a case number.

    Used for the ``{case_no}`` rule-template variable: one anchor that matches every
    rendering, rather than an authored OR-group (CATALOGING_RULES_DESIGN §5.8)."""
    parsed = parse_case_no(text)
    if not parsed:
        return None
    if parsed.county:
        # The county code may be omitted in a document, but a *different* code means a
        # different case, so reject a following 3-digit group that is not this county.
        county = rf"(?:[\s-]?{parsed.county}|(?![\s-]?\d{{3}}(?!\d)))"
    else:
        county = ""
    pattern = (rf"(?<![0-9A-Za-z]){parsed.year}[\s-]?{parsed.kind}[\s-]?0*{parsed.seq}"
               rf"{county}(?![0-9A-Za-z])")
    return re.compile(pattern, re.IGNORECASE)
