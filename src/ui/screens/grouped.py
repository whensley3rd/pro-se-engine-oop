"""The Groups tab: review pending proposals a rule-and-subgroup at a time."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import AppError, GroupDecision, GroupReview, PromotionOverrides, ReviewGroup

from src.ui.screens.base import Field, Screen, Shell, Table, split_list


class GroupedScreen(Screen):
    title = "Groups"

    def __init__(self, parent: tk.Misc, shell: Shell, grouped: GroupReview) -> None:
        self._grouped = grouped
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._groups = Table(
            self,
            (
                ("cluster", "Cluster", 140), ("subgroup", "Subgroup", 160), ("doc_type", "Doc type", 130),
                ("count", "Pending", 60), ("rates", "Extractor success", 180), ("anchors", "Matched in first", 260),
            ),
            height=8,
            stretch=("anchors",),
        )
        self._groups.grid(row=0, column=0, sticky="nsew")

        form = ttk.LabelFrame(self, text="Decide the selected group", padding=8)
        form.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        form.columnconfigure(1, weight=1)
        self._only = Field(form, 0, "Only these proposal ids (blank = all)")
        self._custodian = Field(form, 1, "Set custodian", width=24)
        self._tags = Field(form, 2, "Set issue tags")
        self._reviewer = Field(form, 3, "Reviewer", width=24)
        self._reason = Field(form, 4, "Notes / rejection reason")
        bar = ttk.Frame(form)
        bar.grid(row=5, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(bar, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(bar, text="Approve", command=self._on_approve).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Reject", command=self._on_reject).pack(side="left", padx=(8, 0))

    def refresh(self) -> None:
        self._groups.fill((), self._format)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        if not self._reviewer.get():
            self._reviewer.set(session.user.username)
        try:
            rows = self._grouped.groups(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._groups.fill(rows, self._format)

    def _chosen(self) -> tuple[str, ...]:
        group: ReviewGroup | None = self._groups.first_selected()
        if group is None:
            self._status("Select a group first.")
            return ()
        only = split_list(self._only.get())
        if only and not set(only) <= set(group.proposal_ids):
            self._status("Those proposal ids are not all in the selected group.")
            return ()
        return only or group.proposal_ids

    def _on_approve(self) -> None:
        context, chosen = self._context(), self._chosen()
        if context is None or not chosen:
            return
        overrides = PromotionOverrides(
            custodian=self._custodian.get(), issue_tags=split_list(self._tags.get())
        )
        try:
            result = self._grouped.approve(*context, chosen, self._reviewer.get(), self._reason.get(), overrides)
        except AppError as exc:
            self._fail(exc)
            return
        self._done("approved", result)

    def _on_reject(self) -> None:
        context, chosen = self._context(), self._chosen()
        if context is None or not chosen:
            return
        reason = self._reason.get()
        if not reason:
            self._status("Enter the rejection reason.")
            return
        try:
            result = self._grouped.reject(*context, chosen, self._reviewer.get(), reason)
        except AppError as exc:
            self._fail(exc)
            return
        self._done("rejected", result)

    def _done(self, verb: str, result: GroupDecision) -> None:
        self._only.clear()
        self.refresh()
        failed = ", ".join(pid for pid, _ in result.failed)
        extra = f" Not changed: {failed}." if failed else ""
        self._status(f"{len(result.done)} {verb}.{extra}")

    @staticmethod
    def _format(g: ReviewGroup) -> tuple[str, ...]:
        rates = ", ".join(f"{name} {ok}/{tried}" for name, ok, tried in g.extractor_rates)
        anchors = ", ".join(f"{a.term} (p{a.page} l{a.line})" for a in g.anchors)
        return (g.cluster_id, g.subgroup_key, g.doc_type, str(len(g.proposal_ids)), rates, anchors)
