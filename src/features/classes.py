"""File-backed implementation of ``contracts.DocClassRegistry``.

The table is the human-authored ``data/classes.csv``. It is read on every
call, never written, and loads all or nothing.
"""

from __future__ import annotations

import csv
from pathlib import Path

from contracts import (
    ClassListLoadError,
    DocClass,
    DocClassRegistry,
    Session,
    StorageError,
    UnknownClassError,
    UserAuthenticator,
)

_COLUMNS = ("class_id", "relative_path", "scope")


class ProductionDocClassRegistry(DocClassRegistry):
    """Read-only view of the class table.

    Args:
        authenticator: Validates every session before the file is read.
        classes_csv: The class table.
    """

    def __init__(self, authenticator: UserAuthenticator, classes_csv: str | Path) -> None:
        self._auth = authenticator
        self._csv = Path(classes_csv)

    def classes(self, session: Session) -> list[DocClass]:
        self._auth.current_user(session)
        return _load(self._csv)

    def get(self, session: Session, class_id: str) -> DocClass:
        self._auth.current_user(session)
        for row in _load(self._csv):
            if row.class_id == class_id:
                return row
        raise UnknownClassError(class_id)


def _plain_relative(path: str) -> bool:
    """A path that can only name a folder below the tree root, on Windows too."""
    if "\\" in path or ":" in path:
        return False
    return all(part and part == part.strip().rstrip(".") for part in path.split("/"))


def _load(path: Path) -> list[DocClass]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            header = tuple(reader.fieldnames or ())
            rows = list(reader)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ClassListLoadError((f"{path.name}: {exc}",)) from exc
    if sorted(header) != sorted(_COLUMNS):
        raise ClassListLoadError((f"{path.name}: columns must be {', '.join(_COLUMNS)}",))

    problems: list[str] = []
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    entries: list[DocClass] = []
    for line, row in enumerate(rows, start=2):
        # A short row leaves None values; a long one adds a None key.
        if None in row or any(not (row[name] or "").strip() for name in _COLUMNS):
            problems.append(f"line {line}: needs exactly {len(_COLUMNS)} non-empty values")
            continue
        entry = DocClass(*(row[name] for name in _COLUMNS))
        if entry.class_id.lower() in seen_ids:
            problems.append(f"line {line}: repeated class_id {entry.class_id}")
        if entry.relative_path.lower() in seen_paths:
            problems.append(f"line {line}: repeated relative_path {entry.relative_path}")
        if not _plain_relative(entry.relative_path):
            problems.append(f"line {line}: not a plain relative path {entry.relative_path}")
        seen_ids.add(entry.class_id.lower())
        seen_paths.add(entry.relative_path.lower())
        entries.append(entry)
    if problems:
        raise ClassListLoadError(tuple(problems))
    return sorted(entries, key=lambda c: c.class_id)
