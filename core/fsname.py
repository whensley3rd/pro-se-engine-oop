"""Windows-safe filename sanitising.

Six modules were doing this four different ways and had already drifted:
forms.py sanitised "&", the others did not, so the same title produced
different filenames depending on which module wrote the file.
The stricter set won, so "&" is stripped everywhere.
"""

from __future__ import annotations

import re

# Characters Windows forbids in a path component, plus C0 controls.
ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f&]')
_WHITESPACE = re.compile(r"\s+")


def sanitize(name: str, replacement: str = "_") -> str:
    """Replace Windows-illegal characters in *name* with *replacement*."""
    return ILLEGAL.sub(replacement, name)


def safe_stem(name: str, limit: int | None = None) -> str:
    """Readable stem: illegal chars to spaces, whitespace collapsed."""
    out = _WHITESPACE.sub(" ", sanitize(name, " ")).strip(" .")
    if limit is not None:
        out = out[:limit].strip(" .")
    return out or "_"