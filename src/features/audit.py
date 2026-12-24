"""``contracts.AuditSampler`` composed over intake and review."""

from __future__ import annotations

import csv
import random
import secrets
from datetime import datetime, timezone
from pathlib import Path

from contracts import (
    AuditItem,
    AuditPhase,
    AuditReport,
    AuditSampler,
    FileIntake,
    InvalidAuditError,
    ProposalReview,
    Session,
    StorageError,
)

_EVERY_ROW = 1_000_000


class ProductionAuditSampler(AuditSampler):
    """Draws from what ``intake`` and ``review`` hold; changes nothing."""

    def __init__(self, intake: FileIntake, review: ProposalReview) -> None:
        self._intake = intake
        self._review = review

    def sample(
        self,
        session: Session,
        case_id: int,
        size: int = 10,
        seed: int | None = None,
        run_id: str = "",
        dest_folder: str = "",
    ) -> AuditReport:
        files = self._intake.files(session, case_id, limit=_EVERY_ROW)
        proposals = self._review.proposals(session, case_id, status=None, run_id=run_id or None, limit=_EVERY_ROW)
        docs = self._review.inventory(session, case_id, limit=_EVERY_ROW)
        if size < 1:
            raise InvalidAuditError("size")
        seed = secrets.randbelow(2**31) if seed is None else seed
        names = {f.file_id: f.original_filename for f in files}
        pools = (
            [AuditItem(AuditPhase.INTAKE, f.file_id, f.file_id, f.original_filename, "", f.medium.value) for f in files],
            [AuditItem(AuditPhase.PROPOSAL, p.proposal_id, p.file_id, names.get(p.file_id, ""), p.doc_type,
                       p.match_status.value) for p in proposals],
            [AuditItem(AuditPhase.INVENTORY, d.doc_id, d.parent_file_id, names.get(d.parent_file_id, ""), d.doc_type,
                       d.event_date.isoformat() if d.event_date else "") for d in docs],
        )
        draw = random.Random(seed)
        items = tuple(
            item
            for pool in pools
            for item in sorted(draw.sample(pool, min(size, len(pool))), key=lambda i: i.record_id)
        )
        stamp = datetime.now(timezone.utc)
        path = self._write(dest_folder, stamp, seed, items) if dest_folder else ""
        return AuditReport(stamp, seed, items, path)

    @staticmethod
    def _write(folder: str, stamp: datetime, seed: int, items: tuple[AuditItem, ...]) -> str:
        directory = Path(folder)
        if not directory.is_dir():
            raise InvalidAuditError(folder)
        path = directory / f"audit_{stamp:%Y%m%dT%H%M%S%fZ}_{seed}.csv"
        try:
            with path.open("x", newline="", encoding="utf-8-sig") as handle:
                writer = csv.writer(handle)
                writer.writerow(("phase", "record_id", "file_id", "filename", "doc_type", "detail", "checked", "notes"))
                for i in items:
                    row = (i.phase.value, i.record_id, i.file_id, i.filename, i.doc_type, i.detail, "", "")
                    # a leading =+-@ would be run as a formula when the report is opened in Excel
                    writer.writerow([f"'{v}" if v[:1] in ("=", "+", "-", "@") else v for v in row])
        except OSError as exc:
            raise StorageError(str(exc)) from exc
        return str(path)
