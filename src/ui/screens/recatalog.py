"""The Recatalog tab: preview, apply and undo changes to reviewed documents."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import (
    DOC_STATUSES,
    AppError,
    ColumnChange,
    DocChange,
    DocSelection,
    InventoryEditor,
    PrivilegeClass,
    RecatalogResult,
)

from src.ui.screens.base import Field, Screen, Shell, Table, split_list

_KEEP = ""


class RecatalogScreen(Screen):
    title = "Recatalog"

    def __init__(self, parent: tk.Misc, shell: Shell, editor: InventoryEditor) -> None:
        self._editor = editor
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        which = ttk.LabelFrame(self, text="Which documents (all that you fill in must match)", padding=8)
        which.grid(row=0, column=0, sticky="ew")
        which.columnconfigure(1, weight=1)
        self._ids = Field(which, 0, "Doc ids, comma separated")
        self._where_type = Field(which, 1, "Doc type is", width=24)
        self._where_custodian = Field(which, 2, "Custodian is", width=24)

        what = ttk.LabelFrame(self, text="Change to (blank leaves it)", padding=8)
        what.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        what.columnconfigure(1, weight=1)
        self._type = Field(what, 0, "Doc type", width=24)
        self._custodian = Field(what, 1, "Custodian", width=24)
        self._tags = Field(what, 2, "Issue tags (replace all)")
        ttk.Label(what, text="Privilege").grid(row=3, column=0, sticky="w")
        self._privilege = ttk.Combobox(
            what, state="readonly", width=22, values=(_KEEP, *[p.value for p in PrivilegeClass])
        )
        self._privilege.grid(row=3, column=1, sticky="w")
        ttk.Label(what, text="Status").grid(row=4, column=0, sticky="w")
        self._state = ttk.Combobox(what, state="readonly", width=22, values=(_KEEP, *DOC_STATUSES))
        self._state.grid(row=4, column=1, sticky="w")

        why = ttk.LabelFrame(self, text="Who and why", padding=8)
        why.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        why.columnconfigure(1, weight=1)
        self._reviewer = Field(why, 0, "Reviewer", width=24)
        self._reason = Field(why, 1, "Reason")
        self._first = Field(why, 2, "Undo from log id", width=12)
        self._last = Field(why, 3, "Undo to log id", width=12)
        bar = ttk.Frame(why)
        bar.grid(row=4, column=0, columnspan=2, sticky="e", pady=(8, 0))
        for text, command in (
            ("Preview", lambda: self._change(False)),
            ("Apply", lambda: self._change(True)),
            ("Preview undo", lambda: self._undo(False)),
            ("Apply undo", lambda: self._undo(True)),
        ):
            ttk.Button(bar, text=text, command=command).pack(side="left", padx=(8, 0))

        self._changes = Table(
            self,
            (("doc_id", "Doc", 90), ("column", "Column", 130), ("old", "Old", 220), ("new", "New", 220)),
            height=6,
            stretch=("old", "new"),
        )
        self._changes.grid(row=3, column=0, sticky="nsew", pady=(8, 0))

    def refresh(self) -> None:
        session = self._shell.session
        if session is not None and not self._reviewer.get():
            self._reviewer.set(session.user.username)
        self._changes.fill((), self._format)

    def _change(self, commit: bool) -> None:
        context = self._context()
        if context is None:
            return
        self._changes.fill((), self._format)
        tags = self._tags.get()
        selection = DocSelection(
            doc_ids=tuple(split_list(self._ids.get())),
            doc_type=self._where_type.get(),
            custodian=self._where_custodian.get(),
        )
        privilege = self._privilege.get()
        change = DocChange(
            doc_type=self._type.get() or None,
            custodian=self._custodian.get() or None,
            issue_tags=tuple(split_list(tags)) if tags else None,
            privilege_class=PrivilegeClass(privilege) if privilege else None,
            status=self._state.get() or None,
        )
        try:
            result = self._editor.recatalog(
                *context, selection, change, self._reviewer.get(), self._reason.get(), commit=commit
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._show(result)

    def _undo(self, commit: bool) -> None:
        context = self._context()
        if context is None:
            return
        self._changes.fill((), self._format)
        try:
            result = self._editor.undo(
                *context, self._first.get(), self._last.get(), self._reviewer.get(), self._reason.get(), commit=commit
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._show(result)

    def _show(self, result: RecatalogResult) -> None:
        self._changes.fill(result.changes, self._format)
        if not result.changes:
            self._status("Nothing would change.")
        elif not result.committed:
            self._status(f"Preview: {len(result.changes)} values would change. Nothing was written.")
        else:
            self._status(
                f"{len(result.changes)} values changed, log {result.first_log_id} to {result.last_log_id}."
            )

    @staticmethod
    def _format(c: ColumnChange) -> tuple[str, str, str, str]:
        return (c.doc_id, c.column, c.old, c.new)
