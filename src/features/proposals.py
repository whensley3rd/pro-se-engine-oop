"""SQLite-backed implementation of ``contracts.ProposalReview``.

The only class that writes ``Doc_Inventory`` (``catalog_inventory``). The
classifier appends proposals; a human promotes or rejects them here, every
decision goes to the append-only ``catalog_decision_log``, and nothing is
ever deleted. Ported from ``pro-se-litigation-engine/app/proposals.py``
(the staging workbook) with the promotion step the original left to the
human review UI.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from contracts import (
    CaseRegistry,
    DecisionLogEntry,
    DocRecord,
    DocTypeRegistry,
    EventDateBasis,
    FileIntake,
    LogAction,
    MatchStatus,
    OcrQualityStatus,
    PrivilegeClass,
    PromotionOverrides,
    Proposal,
    ProposalReview,
    ProposalStateError,
    RegistryLoadError,
    ReviewStatus,
    RuleStatus,
    Session,
    SourceContext,
    StorageError,
    UnknownDocTypeError,
    UnknownProposalError,
    UserAuthenticator,
    Vocabulary,
    VocabularyError,
)
from src.features.catalog_engine import (
    CATALOG_SCHEMA,
    allowed_check,
    dump_json,
    format_id,
    insert_decision,
    load_anchors,
    load_flags,
    load_pairs,
    load_strings,
    now,
    other_dates,
    parse_id,
    validate_field_value,
)

#: Field kinds whose values are categories and so are checked at promotion.
_CATEGORY_KINDS = ("party_ref", "custodian_ref", "event_date_basis_ref", "enum")

_PROPOSAL_COLUMNS = (
    "id, file_id, run_id, proposed_at, match_status, rule_id, rule_version, rule_status, conflicting_rule_ids,"
    " doc_type, document_family, proposed_fields, extracted_fields, extractor_success, event_date,"
    " event_date_basis, privilege_class, ocr_quality_status, needs_reocr, source_context, matched_anchors,"
    " possible_combined_pdf, review_warnings, cluster_id, subgroup_key, review_status, reviewed_by, reviewed_at,"
    " review_notes, promoted_to_doc_id"
)
_DOC_COLUMNS = (
    "id, parent_file_id, parent_doc_id, page_range, split_status, doc_type, document_family, event_date,"
    " event_date_basis, secondary_dates, custodian, fields, content_hash, document_family_id, canonical,"
    " privilege_class, issue_tags, excerpt_of_doc_id, status, last_modified, modified_by, promoted_from_proposal_id"
)
_LOG_COLUMNS = "id, logged_at, subject_id, action, from_value, to_value, reason, actor, rule_id, rule_version"


def _proposal_id(row_id: int) -> str:
    return format_id("P", row_id, 6)


def _doc_id(row_id: int) -> str:
    return format_id("D", row_id, 6)


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _row_to_proposal(row: tuple) -> Proposal:
    (
        row_id, file_id, run_id, proposed_at, match_status, rule_id, rule_version, rule_status, conflicting,
        doc_type, family, proposed_fields, extracted_fields, extractor_success, event_date, basis, privilege,
        ocr_status, needs_reocr, source, anchors, combined, warnings, cluster_id, subgroup_key, review_status,
        reviewed_by, reviewed_at, review_notes, promoted_to,
    ) = row
    return Proposal(
        proposal_id=_proposal_id(int(row_id)),
        file_id=file_id,
        run_id=run_id,
        proposed_at=datetime.fromisoformat(proposed_at),
        match_status=MatchStatus(match_status),
        rule_id=rule_id,
        rule_version=int(rule_version) if rule_version is not None else None,
        rule_status=RuleStatus(rule_status) if rule_status else None,
        conflicting_rule_ids=load_strings(conflicting),
        doc_type=doc_type,
        document_family=family,
        proposed_fields=load_pairs(proposed_fields),
        extracted_fields=load_pairs(extracted_fields),
        extractor_success=load_flags(extractor_success),
        event_date=_date(event_date),
        event_date_basis=EventDateBasis(basis),
        privilege_class=PrivilegeClass(privilege),
        ocr_quality_status=OcrQualityStatus(ocr_status),
        needs_reocr=bool(needs_reocr),
        source_context=SourceContext(source),
        matched_anchors=load_anchors(anchors),
        possible_combined_pdf=bool(combined),
        review_warnings=load_strings(warnings),
        cluster_id=cluster_id,
        subgroup_key=subgroup_key,
        review_status=ReviewStatus(review_status),
        reviewed_by=reviewed_by,
        reviewed_at=_dt(reviewed_at),
        review_notes=review_notes,
        promoted_to_doc_id=promoted_to,
    )


def _row_to_doc(row: tuple) -> DocRecord:
    (
        row_id, parent_file_id, parent_doc_id, page_range, split_status, doc_type, family, event_date, basis,
        secondary, custodian, fields, content_hash, family_id, canonical, privilege, issue_tags, excerpt_of,
        status, last_modified, modified_by, promoted_from,
    ) = row
    return DocRecord(
        doc_id=_doc_id(int(row_id)),
        parent_file_id=parent_file_id,
        parent_doc_id=parent_doc_id,
        page_range=page_range,
        split_status=split_status,
        doc_type=doc_type,
        document_family=family,
        event_date=_date(event_date),
        event_date_basis=EventDateBasis(basis),
        secondary_dates=tuple((EventDateBasis(b), date.fromisoformat(d)) for b, d in json.loads(secondary or "[]")),
        custodian=custodian,
        fields=load_pairs(fields),
        content_hash=content_hash,
        document_family_id=family_id,
        canonical=bool(canonical),
        privilege_class=PrivilegeClass(privilege),
        issue_tags=load_strings(issue_tags),
        excerpt_of_doc_id=excerpt_of,
        status=status,
        last_modified=datetime.fromisoformat(last_modified),
        modified_by=modified_by,
        promoted_from_proposal_id=promoted_from,
    )


def _row_to_log(row: tuple) -> DecisionLogEntry:
    row_id, logged_at, subject_id, action, from_value, to_value, reason, actor, rule_id, rule_version = row
    return DecisionLogEntry(
        log_id=format_id("L", int(row_id), 6),
        logged_at=datetime.fromisoformat(logged_at),
        subject_id=subject_id,
        action=LogAction(action),
        from_value=from_value,
        to_value=to_value,
        reason=reason,
        actor=actor,
        rule_id=rule_id,
        rule_version=int(rule_version) if rule_version is not None else None,
    )


class ProductionProposalReview(ProposalReview):
    """Proposal listing, promotion, rejection, inventory and log on SQLite.

    Args:
        db_path: Database file shared with the other production features.
        authenticator: Kept for parity; sessions are validated through ``cases``.
        cases: Resolves the case before any read.
        intake: Supplies the file's hash for the inventory row.
        registry: Supplies the document family of the promoted doc-type.
        vocabulary: Every category value is validated against it.
    """

    def __init__(
        self,
        db_path: str | Path,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        registry: DocTypeRegistry,
        vocabulary: Vocabulary,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._registry = registry
        self._vocabulary = vocabulary
        try:
            self._db = sqlite3.connect(str(db_path))
            self._db.executescript(CATALOG_SCHEMA)
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Contract
    # ------------------------------------------------------------------ #

    def proposals(
        self,
        session: Session,
        case_id: int,
        status: ReviewStatus | None = ReviewStatus.PENDING,
        run_id: str | None = None,
        limit: int = 200,
    ) -> list[Proposal]:
        self._cases.get_case(session, case_id)
        sql = f"SELECT {_PROPOSAL_COLUMNS} FROM catalog_proposals WHERE case_id = ?"
        params: list = [case_id]
        if status is not None:
            sql += " AND review_status = ?"
            params.append(status.value)
        if run_id is not None:
            sql += " AND run_id = ?"
            params.append(run_id)
        sql += " ORDER BY id LIMIT ?"
        params.append(limit)
        return [_row_to_proposal(r) for r in self._query(sql, tuple(params))]

    def get_proposal(self, session: Session, case_id: int, proposal_id: str) -> Proposal:
        self._cases.get_case(session, case_id)
        return self._find(case_id, proposal_id)

    def promote(
        self,
        session: Session,
        case_id: int,
        proposal_id: str,
        reviewer: str,
        notes: str = "",
        overrides: PromotionOverrides | None = None,
    ) -> DocRecord:
        self._cases.get_case(session, case_id)
        p = self._find(case_id, proposal_id)
        if p.review_status is not ReviewStatus.PENDING:
            raise ProposalStateError(proposal_id)
        ov = overrides or PromotionOverrides()
        doc_type = ov.doc_type or (p.doc_type if p.match_status is MatchStatus.MATCHED else None)
        if doc_type is None:
            raise ProposalStateError(proposal_id)
        allowed = self._allowed(session, case_id)
        if not allowed("doc_type", doc_type):
            raise VocabularyError(doc_type)
        if ov.custodian and not allowed("custodian", ov.custodian):
            raise VocabularyError(ov.custodian)
        for tag in ov.issue_tags:
            if not allowed("issue_tag", tag):
                raise VocabularyError(tag)
        privilege = ov.privilege_class or p.privilege_class
        if not allowed("privilege_class", privilege.value):
            raise VocabularyError(privilege.value)
        family, fields, secondary = self._resolve(session, p, doc_type, ov, allowed)
        stamp = now()
        try:
            with self._db:
                cur = self._db.execute(
                    "INSERT INTO catalog_inventory (case_id, parent_file_id, parent_doc_id, page_range, split_status,"
                    " doc_type, document_family, event_date, event_date_basis, secondary_dates, custodian, fields,"
                    " content_hash, document_family_id, canonical, privilege_class, issue_tags, excerpt_of_doc_id,"
                    " status, last_modified, modified_by, promoted_from_proposal_id)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        case_id, p.file_id, None, "", "not_split", doc_type, family,
                        p.event_date.isoformat() if p.event_date else None, p.event_date_basis.value,
                        dump_json([[basis.value, day.isoformat()] for basis, day in secondary]),
                        ov.custodian, dump_json(fields),
                        self._intake.get_file(session, case_id, p.file_id).sha256, p.cluster_id, 1,
                        privilege.value, dump_json(list(ov.issue_tags)), None, "active", stamp.isoformat(), reviewer,
                        p.proposal_id,
                    ),
                )
                doc_row = int(cur.lastrowid)
                self._db.execute(
                    "UPDATE catalog_proposals SET review_status = ?, reviewed_by = ?, reviewed_at = ?, review_notes = ?,"
                    " promoted_to_doc_id = ? WHERE id = ?",
                    (ReviewStatus.PROMOTED.value, reviewer, stamp.isoformat(), notes, _doc_id(doc_row), parse_id(p.proposal_id, "P")),
                )
                insert_decision(
                    self._db, case_id, p.proposal_id, LogAction.PROMOTE, p.doc_type, doc_type, notes, reviewer,
                    p.rule_id or "", p.rule_version, commit=False,
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        rows = self._query(f"SELECT {_DOC_COLUMNS} FROM catalog_inventory WHERE id = ?", (doc_row,))
        return _row_to_doc(rows[0])

    def reject(self, session: Session, case_id: int, proposal_id: str, reviewer: str, reason: str) -> Proposal:
        self._cases.get_case(session, case_id)
        p = self._find(case_id, proposal_id)
        if p.review_status is not ReviewStatus.PENDING:
            raise ProposalStateError(proposal_id)
        try:
            with self._db:
                self._db.execute(
                    "UPDATE catalog_proposals SET review_status = ?, reviewed_by = ?, reviewed_at = ?, review_notes = ?"
                    " WHERE id = ?",
                    (ReviewStatus.REJECTED.value, reviewer, now().isoformat(), reason, parse_id(proposal_id, "P")),
                )
                insert_decision(
                    self._db, case_id, p.proposal_id, LogAction.DEMOTE, p.doc_type, "", reason, reviewer,
                    p.rule_id or "", p.rule_version, commit=False,
                )
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
        return self._find(case_id, proposal_id)

    def inventory(self, session: Session, case_id: int, limit: int = 200) -> list[DocRecord]:
        self._cases.get_case(session, case_id)
        rows = self._query(
            f"SELECT {_DOC_COLUMNS} FROM catalog_inventory WHERE case_id = ? ORDER BY id LIMIT ?", (case_id, limit)
        )
        return [_row_to_doc(r) for r in rows]

    def decision_log(self, session: Session, case_id: int, subject_id: str | None = None) -> list[DecisionLogEntry]:
        self._cases.get_case(session, case_id)
        sql = f"SELECT {_LOG_COLUMNS} FROM catalog_decision_log WHERE case_id = ?"
        params: list = [case_id]
        if subject_id is not None:
            sql += " AND subject_id = ?"
            params.append(subject_id)
        sql += " ORDER BY id"
        return [_row_to_log(r) for r in self._query(sql, tuple(params))]

    # ------------------------------------------------------------------ #
    # Private
    # ------------------------------------------------------------------ #

    def _allowed(self, session: Session, case_id: int):
        values: dict[str, set[str]] = {}
        for entry in self._vocabulary.entries(session, case_id):
            if not entry.deprecated:
                values.setdefault(entry.field_name, set()).add(entry.value)
        return allowed_check(values)

    def _resolve(
        self, session: Session, p: Proposal, doc_type: str, ov: PromotionOverrides, allowed
    ) -> tuple[str, list[tuple[str, str]], tuple]:
        """Document family of the promoted type and the merged field set:
        proposed values, then extracted, then the human's overrides, each
        category-kind override checked against the vocabulary."""
        try:
            entry = self._registry.get(session, doc_type)
            family = entry.family
            specs = {f.name: f for f in entry.fields}
            event_field = entry.event_date_field
        except (UnknownDocTypeError, RegistryLoadError):
            family = p.document_family if p.doc_type == doc_type else "unknown"
            specs = {}
            event_field = None
        fields = {**dict(p.proposed_fields), **dict(p.extracted_fields)}
        for name, value in ov.fields:
            spec = specs.get(name)
            if spec is not None and spec.kind in _CATEGORY_KINDS:
                ok, norm, _ = validate_field_value(spec, value, allowed)
                if not ok:
                    raise VocabularyError(f"{name}={value}")
                value = norm
            fields[name] = value
        return family, list(fields.items()), other_dates(specs, event_field, fields)

    def _find(self, case_id: int, proposal_id: str) -> Proposal:
        row_id = parse_id(proposal_id, "P")
        rows = [] if row_id is None else self._query(
            f"SELECT {_PROPOSAL_COLUMNS} FROM catalog_proposals WHERE id = ? AND case_id = ?", (row_id, case_id)
        )
        if not rows:
            raise UnknownProposalError(proposal_id)
        return _row_to_proposal(rows[0])

    def _query(self, sql: str, params: tuple = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc
