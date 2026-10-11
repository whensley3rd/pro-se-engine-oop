"""Review tab: proposals, the human-gated promotion, the inventory and the log."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import (
    AppError,
    DecisionLogEntry,
    DocRecord,
    PrivilegeClass,
    PromotionOverrides,
    Proposal,
    ProposalReview,
    ReviewStatus,
)

from src.ui.screens.base import Field, Screen, Shell, Table, fmt_date, fmt_dt, split_list

_STATUS_FILTERS: dict[str, ReviewStatus | None] = {
    "Pending": ReviewStatus.PENDING,
    "Promoted": ReviewStatus.PROMOTED,
    "Rejected": ReviewStatus.REJECTED,
    "All": None,
}


class ReviewScreen(Screen):
    title = "Review"

    def __init__(self, parent: tk.Misc, shell: Shell, review: ProposalReview) -> None:
        self._review = review
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        tabs = ttk.Notebook(self)
        tabs.grid(row=0, column=0, sticky="nsew")
        tabs.add(self._build_proposals(tabs), text="Proposals")
        tabs.add(self._build_inventory(tabs), text="Inventory")
        tabs.add(self._build_log(tabs), text="Decision log")

    def _build_proposals(self, parent: ttk.Notebook) -> ttk.Frame:
        f = ttk.Frame(parent, padding=8)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=2)
        f.rowconfigure(2, weight=1)

        filters = ttk.Frame(f)
        filters.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(filters, text="Show").pack(side="left")
        self._status_filter = ttk.Combobox(filters, state="readonly", width=10, values=list(_STATUS_FILTERS))
        self._status_filter.set("Pending")
        self._status_filter.pack(side="left", padx=(4, 16))
        ttk.Label(filters, text="Run").pack(side="left")
        self._run_filter = ttk.Entry(filters, width=10)
        self._run_filter.pack(side="left", padx=(4, 16))
        ttk.Button(filters, text="Refresh", command=self._refresh_proposals).pack(side="left")

        self._proposals = Table(
            f,
            (
                ("proposal_id", "Proposal", 80),
                ("file_id", "File", 80),
                ("run_id", "Run", 70),
                ("match", "Match", 90),
                ("doc_type", "Doc type", 160),
                ("rule", "Rule", 120),
                ("review", "Review", 90),
                ("reviewer", "Reviewed by", 100),
            ),
            height=8,
            stretch=("doc_type",),
        )
        self._proposals.grid(row=1, column=0, sticky="nsew")
        self._proposals.on_select(self._on_proposal_selected)

        lower = ttk.Frame(f)
        lower.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        lower.columnconfigure(0, weight=1)
        lower.columnconfigure(1, weight=1)
        lower.rowconfigure(0, weight=1)

        detail_box = ttk.LabelFrame(lower, text="Selected proposal", padding=4)
        detail_box.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        detail_box.columnconfigure(0, weight=1)
        detail_box.rowconfigure(0, weight=1)
        self._detail = tk.Text(detail_box, height=10, width=50, wrap="word", state="disabled", font=("Courier New", 9))
        self._detail.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(detail_box, orient="vertical", command=self._detail.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self._detail.configure(yscrollcommand=bar.set)

        form = ttk.LabelFrame(lower, text="Decision", padding=8)
        form.grid(row=0, column=1, sticky="nsew")
        form.columnconfigure(1, weight=1)
        self._reviewer = Field(form, 0, "Reviewer", width=24)
        self._notes = Field(form, 1, "Notes / reason", width=24)
        self._doc_type = Field(form, 2, "Doc type override", width=24)
        self._custodian = Field(form, 3, "Custodian", width=24)
        self._issue_tags = Field(form, 4, "Issue tags (comma separated)", width=24)
        ttk.Label(form, text="Privilege").grid(row=5, column=0, sticky="w", pady=2, padx=(0, 8))
        self._privilege = ttk.Combobox(form, state="readonly", width=22, values=["(keep proposed)"] + [p.value for p in PrivilegeClass])
        self._privilege.current(0)
        self._privilege.grid(row=5, column=1, sticky="w", pady=2)
        buttons = ttk.Frame(form)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(buttons, text="Promote to inventory", command=self._on_promote).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Reject", command=self._on_reject).pack(side="left")
        return f

    def _build_inventory(self, parent: ttk.Notebook) -> ttk.Frame:
        f = ttk.Frame(parent, padding=8)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(0, weight=1)
        self._inventory = Table(
            f,
            (
                ("doc_id", "Doc", 80),
                ("file_id", "File", 80),
                ("doc_type", "Doc type", 160),
                ("family", "Family", 120),
                ("event_date", "Event date", 90),
                ("basis", "Basis", 110),
                ("custodian", "Custodian", 100),
                ("privilege", "Privilege", 100),
                ("tags", "Issue tags", 160),
                ("promoted_from", "From proposal", 90),
                ("modified", "Modified", 140),
            ),
            height=14,
            stretch=("doc_type", "tags"),
        )
        self._inventory.grid(row=0, column=0, sticky="nsew")
        ttk.Button(f, text="Refresh", command=self._refresh_inventory).grid(row=1, column=0, sticky="e", pady=(8, 0))
        return f

    def _build_log(self, parent: ttk.Notebook) -> ttk.Frame:
        f = ttk.Frame(parent, padding=8)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)
        filters = ttk.Frame(f)
        filters.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(filters, text="Subject id (file, proposal, rule or doc)").pack(side="left")
        self._subject_filter = ttk.Entry(filters, width=16)
        self._subject_filter.pack(side="left", padx=(4, 16))
        ttk.Button(filters, text="Refresh", command=self._refresh_log).pack(side="left")
        self._log = Table(
            f,
            (
                ("log_id", "Log", 70),
                ("logged_at", "When", 140),
                ("subject", "Subject", 90),
                ("action", "Action", 110),
                ("from", "From", 140),
                ("to", "To", 140),
                ("reason", "Reason", 200),
                ("actor", "Actor", 80),
                ("rule", "Rule", 120),
            ),
            height=14,
            stretch=("reason",),
        )
        self._log.grid(row=1, column=0, sticky="nsew")
        return f

    def refresh(self) -> None:
        session = self._shell.session
        if session is not None and not self._reviewer.get():
            self._reviewer.set(session.user.username)
        self._refresh_proposals()
        self._refresh_inventory()
        self._refresh_log()

    # --- handlers: one interface call each --------------------------------- #

    def _refresh_proposals(self) -> None:
        self._proposals.fill((), lambda r: r)
        self._show_detail(None)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        status = _STATUS_FILTERS[self._status_filter.get()]
        run_id = self._run_filter.get().strip() or None
        try:
            rows = self._review.proposals(session, case_id, status=status, run_id=run_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._proposals.fill(rows, self._format_proposal)

    def _refresh_inventory(self) -> None:
        self._inventory.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._review.inventory(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._inventory.fill(rows, self._format_doc)

    def _refresh_log(self) -> None:
        self._log.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        subject = self._subject_filter.get().strip() or None
        try:
            rows = self._review.decision_log(session, case_id, subject_id=subject)
        except AppError as exc:
            self._fail(exc)
            return
        self._log.fill(rows, self._format_log)

    def _on_proposal_selected(self) -> None:
        self._show_detail(self._proposals.first_selected())

    def _on_promote(self) -> None:
        context = self._context()
        proposal = self._proposals.first_selected()
        if context is None:
            return
        if proposal is None:
            self._status("Select a proposal first.")
            return
        reviewer = self._reviewer.get()
        if not reviewer:
            self._status("Enter the reviewer's name.")
            return
        privilege = self._privilege.get()
        overrides = PromotionOverrides(
            doc_type=self._doc_type.get() or None,
            custodian=self._custodian.get(),
            issue_tags=split_list(self._issue_tags.get()),
            privilege_class=PrivilegeClass(privilege) if privilege in PrivilegeClass._value2member_map_ else None,
        )
        session, case_id = context
        try:
            doc = self._review.promote(session, case_id, proposal.proposal_id, reviewer, self._notes.get(), overrides)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(f"Promoted {proposal.proposal_id} to inventory row {doc.doc_id} ({doc.doc_type}).")
        self._clear_form()
        self.refresh()

    def _on_reject(self) -> None:
        context = self._context()
        proposal = self._proposals.first_selected()
        if context is None:
            return
        if proposal is None:
            self._status("Select a proposal first.")
            return
        reviewer, reason = self._reviewer.get(), self._notes.get()
        if not reviewer or not reason:
            self._status("Enter the reviewer's name and a reason before rejecting.")
            return
        session, case_id = context
        try:
            rejected = self._review.reject(session, case_id, proposal.proposal_id, reviewer, reason)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(f"Rejected {rejected.proposal_id}: {reason}")
        self._clear_form()
        self.refresh()

    # --- rendering ---------------------------------------------------------- #

    def _clear_form(self) -> None:
        for field in (self._notes, self._doc_type, self._custodian, self._issue_tags):
            field.clear()
        self._privilege.current(0)

    def _show_detail(self, p: Proposal | None) -> None:
        self._detail.configure(state="normal")
        self._detail.delete("1.0", "end")
        if p is not None:
            self._detail.insert("end", self._format_detail(p))
        self._detail.configure(state="disabled")

    @staticmethod
    def _format_detail(p: Proposal) -> str:
        pairs = lambda rows: ", ".join(f"{k}={v}" for k, v in rows) or "-"  # noqa: E731
        anchors = "; ".join(f"{a.term} @ p{a.page} l{a.line} [{a.anchor_class}]" for a in p.matched_anchors) or "-"
        lines = [
            f"Proposal {p.proposal_id}  file {p.file_id}  run {p.run_id}  at {fmt_dt(p.proposed_at)}",
            f"Match: {p.match_status.value}  rule: {p.rule_id or '-'} v{p.rule_version or '-'} ({p.rule_status.value if p.rule_status else '-'})",
            f"Conflicting rules: {', '.join(p.conflicting_rule_ids) or '-'}",
            f"Doc type: {p.doc_type}  family: {p.document_family}",
            f"Proposed fields: {pairs(p.proposed_fields)}",
            f"Extracted fields: {pairs(p.extracted_fields)}",
            f"Extractors: {pairs(p.extractor_success)}",
            f"Event date: {fmt_date(p.event_date) or '-'} ({p.event_date_basis.value})  privilege: {p.privilege_class.value}",
            f"OCR: {p.ocr_quality_status.value}  needs re-OCR: {p.needs_reocr}  source: {p.source_context.value}",
            f"Anchors: {anchors}",
            f"Combined PDF? {p.possible_combined_pdf}  warnings: {', '.join(p.review_warnings) or '-'}",
            f"Cluster {p.cluster_id}  subgroup {p.subgroup_key}",
            f"Review: {p.review_status.value}  by {p.reviewed_by or '-'} at {fmt_dt(p.reviewed_at) or '-'}  notes: {p.review_notes or '-'}",
            f"Promoted to: {p.promoted_to_doc_id or '-'}",
        ]
        return "\n".join(lines)

    @staticmethod
    def _format_proposal(p: Proposal) -> tuple[str, str, str, str, str, str, str, str]:
        rule = f"{p.rule_id} v{p.rule_version}" if p.rule_id else ""
        return (p.proposal_id, p.file_id, p.run_id, p.match_status.value, p.doc_type, rule, p.review_status.value, p.reviewed_by)

    @staticmethod
    def _format_doc(d: DocRecord) -> tuple[str, ...]:
        return (
            d.doc_id,
            d.parent_file_id,
            d.doc_type,
            d.document_family,
            fmt_date(d.event_date),
            d.event_date_basis.value,
            d.custodian,
            d.privilege_class.value,
            ", ".join(d.issue_tags),
            d.promoted_from_proposal_id,
            fmt_dt(d.last_modified),
        )

    @staticmethod
    def _format_log(e: DecisionLogEntry) -> tuple[str, ...]:
        rule = f"{e.rule_id} v{e.rule_version}" if e.rule_id else ""
        return (e.log_id, fmt_dt(e.logged_at), e.subject_id, e.action.value, e.from_value, e.to_value, e.reason, e.actor, rule)
