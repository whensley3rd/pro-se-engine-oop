"""The Ledger tab: the Excel master ledger of the selected case."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import AppError, CaseLedger, LedgerIssue, LedgerIssueCode

from src.ui.screens.base import Screen, Shell, Table

_ISSUES = {
    LedgerIssueCode.CONFLICT: "Changed in both places; the workbook value was kept",
    LedgerIssueCode.RESTORED: "Deleted or edited where that is not allowed; written back",
    LedgerIssueCode.INVALID: "Value the application cannot accept; left as it is",
}


class LedgerScreen(Screen):
    title = "Ledger"

    def __init__(self, parent: tk.Misc, shell: Shell, ledger: CaseLedger) -> None:
        self._ledger = ledger
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        ttk.Label(
            self,
            text="The workbook is the main record. Set both ledger paths in Case settings, "
            "and close the workbook in Excel before syncing.",
            wraplength=700,
        ).grid(row=0, column=0, sticky="w")
        bar = ttk.Frame(self)
        bar.grid(row=1, column=0, sticky="ew", pady=8)
        ttk.Button(bar, text="Check", command=self._on_check).pack(side="left")
        ttk.Button(bar, text="Sync ledger", command=self._on_sync).pack(side="left", padx=(8, 0))
        self._issues = Table(
            self,
            (("sheet", "Sheet", 140), ("record", "Record", 100), ("issue", "Issue", 420)),
            height=10,
            stretch=("issue",),
        )
        self._issues.grid(row=2, column=0, sticky="nsew")

    def refresh(self) -> None:
        self._issues.fill((), self._format)

    def _on_check(self) -> None:
        context = self._context()
        if context is None:
            return
        try:
            state = self._ledger.status(*context)
        except AppError as exc:
            self._fail(exc)
            return
        made = "" if state.exists else " (not created yet)"
        self._status(f"{state.path}{made}: {state.pending} rows to reconcile.")

    def _on_sync(self) -> None:
        context = self._context()
        if context is None:
            return
        self._issues.fill((), self._format)
        try:
            report = self._ledger.sync(*context)
        except AppError as exc:
            self._fail(exc)
            return
        self._issues.fill(report.issues, self._format)
        made = "Created" if report.created else "Synced"
        self._status(
            f"{made} {report.path}: {report.written} rows written, {report.read_back} read from Excel, "
            f"{len(report.issues)} issues."
        )

    @staticmethod
    def _format(issue: LedgerIssue) -> tuple[str, str, str]:
        return (issue.sheet, issue.record_id, _ISSUES[issue.code])
