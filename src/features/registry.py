"""File-backed implementation of ``contracts.DocTypeRegistry`` (layer 2).

The registry is the folder of human-authored ``<doc_type>.yaml`` files
ported from ``pro-se-litigation-engine/app/doc_types/`` (the repo ships the
starter set under ``data/doc_types/``). It is read on every call so an
edit made while the classifier is paused is seen on ``RELOAD``; it is never
written here. Entries are validated against the *seed* vocabulary sheet
(the CSV every case's vocabulary starts from), since the registry is global
and the per-case vocabulary only ever extends the seed. Validation is all
or nothing: one bad file and nothing loads.

What the contract's ``DocType`` cannot carry, the doc-type's default
extractors, stays here privately (``_default_extractors``) for the rule
library and the classifier.
"""

from __future__ import annotations

from pathlib import Path

from contracts import (
    DocType,
    DocTypeRegistry,
    RegistryLoadError,
    Session,
    StorageError,
    UnknownDocTypeError,
    UserAuthenticator,
)
from src.features.catalog_engine import _DocTypeEntry, load_doc_types, read_vocabulary_csv, seed_values


class ProductionDocTypeRegistry(DocTypeRegistry):
    """Read-only view of the doc-type YAML files.

    Args:
        authenticator: Validates every session before a file is read.
        doc_types_dir: Folder of ``<doc_type>.yaml`` files.
        vocabulary_csv: The seed vocabulary sheet the entries are checked against.
    """

    def __init__(self, authenticator: UserAuthenticator, doc_types_dir: str | Path, vocabulary_csv: str | Path) -> None:
        self._auth = authenticator
        self._dir = Path(doc_types_dir)
        self._csv = Path(vocabulary_csv)

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def doc_types(self, session: Session) -> list[DocType]:
        self._auth.current_user(session)
        entries = self._load()
        return [entries[name].doc_type for name in sorted(entries)]

    def get(self, session: Session, name: str) -> DocType:
        self._auth.current_user(session)
        entry = self._load().get(name)
        if entry is None:
            raise UnknownDocTypeError(name)
        return entry.doc_type

    # ------------------------------------------------------------------ #
    # Private: shared with the rule library and the classifier
    # ------------------------------------------------------------------ #

    def _load(self) -> dict[str, _DocTypeEntry]:
        """Every entry, validated; raises ``RegistryLoadError`` / ``StorageError``."""
        return load_registry(self._dir, self._csv)

    def _default_extractors(self, name: str) -> tuple[tuple[str, str], ...]:
        entry = self._load().get(name)
        return entry.default_extractors if entry else ()


def load_registry(doc_types_dir: Path, vocabulary_csv: Path) -> dict[str, _DocTypeEntry]:
    """The validated registry, as the production classes and the test harness
    load it. Raises ``RegistryLoadError`` naming every problem, or
    ``StorageError`` when the files cannot be read."""
    try:
        vocabulary = seed_values(read_vocabulary_csv(Path(vocabulary_csv)))
        entries, problems = load_doc_types(Path(doc_types_dir), vocabulary)
    except OSError as exc:
        raise StorageError(str(exc)) from exc
    if problems:
        raise RegistryLoadError(problems)
    return entries
