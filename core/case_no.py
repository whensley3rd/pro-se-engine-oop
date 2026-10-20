"""NC case-number grammar.

Byte-identical copies lived in cases.py, catalog_engine.py, mail.py and
src/testing/mocks.py.
"""

from __future__ import annotations

import re

CASE_NO_RE = re.compile(r"^\s*(\d{2})[\s-]*([A-Za-z]{1,4})[\s-]*(\d{1,6})(?:[\s-]*(\d{3}))?\s*$")


def match(text: str | None) -> re.Match | None:
    """Match *text* against the case-number grammar, or None."""
    return CASE_NO_RE.match(text or "")