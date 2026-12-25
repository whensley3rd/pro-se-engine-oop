"""``contracts.Projector`` over the reviewed inventory."""

from __future__ import annotations

import hashlib
import os
import shutil
import string
from pathlib import Path

from contracts import (
    FILENAME_FIELDS,
    CaseRegistry,
    DocRecord,
    FileIntake,
    InvalidTemplateError,
    ProjectedFile,
    ProjectionFolderError,
    ProjectionReport,
    ProjectionState,
    Projector,
    ProposalReview,
    Session,
    StorageError,
)
from core.fsname import safe_stem

_EVERY_ROW = 1_000_000


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ProductionProjector(Projector):
    """Copies originals into ``by_type``, ``by_date`` and ``by_custodian``."""

    def __init__(self, cases: CaseRegistry, intake: FileIntake, review: ProposalReview) -> None:
        self._cases = cases
        self._intake = intake
        self._review = review

    def project(self, session: Session, case_id: int, dest_folder: str, commit: bool = False) -> ProjectionReport:
        template = self._cases.settings(session, case_id).filename_template
        root = Path(dest_folder)
        if not dest_folder.strip() or not root.is_dir():
            raise ProjectionFolderError(dest_folder)
        self._check(template)
        files = []
        try:
            for doc in self._review.inventory(session, case_id, limit=_EVERY_ROW):
                if doc.status != "active":
                    continue
                source = Path(self._intake.get_file(session, case_id, doc.parent_file_id).original_path)
                intact = source.is_file() and _sha256(source) == doc.content_hash
                name = self._name(template, doc, source)
                for folder in self._folders(doc):
                    target = root / folder / name
                    state = self._state(target, doc.content_hash) if intact else ProjectionState.MISSING
                    if commit and state is ProjectionState.NEW:
                        self._copy(source, target)
                    files.append(ProjectedFile(doc.doc_id, str(source), f"{folder}/{name}", state))
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        return ProjectionReport(str(root), tuple(files), commit)

    @staticmethod
    def _check(template: str) -> None:
        try:
            parts = list(string.Formatter().parse(template))
        except ValueError as exc:
            raise InvalidTemplateError(template) from exc
        names = [name for _, name, _, _ in parts if name is not None]
        plain = all(not spec and not conversion for _, _, spec, conversion in parts)
        if "doc_id" not in names or not set(names) <= set(FILENAME_FIELDS) or not plain:
            raise InvalidTemplateError(template)

    @staticmethod
    def _name(template: str, doc: DocRecord, source: Path) -> str:
        stem = template.format(
            event_date=doc.event_date.isoformat() if doc.event_date else "undated",
            doc_type=doc.doc_type,
            custodian=doc.custodian or "unassigned",
            doc_id=doc.doc_id,
            original_stem=source.stem,
        )
        # the id is appended if the length cap would cut it off
        cut = safe_stem(stem, 120)
        if doc.doc_id not in cut:
            cut = f"{safe_stem(stem, 110)}_{doc.doc_id}"
        return cut + source.suffix.lower()

    @staticmethod
    def _folders(doc: DocRecord) -> tuple[str, str, str]:
        year = str(doc.event_date.year) if doc.event_date else "undated"
        return (
            f"by_type/{safe_stem(doc.doc_type, 60)}",
            f"by_date/{year}",
            f"by_custodian/{safe_stem(doc.custodian or 'unassigned', 60)}",
        )

    @staticmethod
    def _state(target: Path, content_hash: str) -> ProjectionState:
        if not os.path.lexists(target):
            return ProjectionState.NEW
        same = target.is_file() and _sha256(target) == content_hash
        return ProjectionState.PRESENT if same else ProjectionState.CONFLICT

    @staticmethod
    def _copy(source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as reading, target.open("xb") as writing:
            shutil.copyfileobj(reading, writing)
