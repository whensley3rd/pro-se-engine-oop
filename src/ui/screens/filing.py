"""The Filing tab: create the class folder tree and give inventory documents
their filing class."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import AppError, ClassAssignment, DocClass, DocClassRegistry, DocFiling

from src.ui.screens.base import Field, Screen, Shell, Table, fmt_dt

_VIEWS = ("Current classes", "History")


class FilingScreen(Screen):
    title = "Filing"

    def __init__(self, parent: tk.Misc, shell: Shell, filing: DocFiling, registry: DocClassRegistry) -> None:
        self._filing = filing
        self._registry = registry
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=2)
        self.rowconfigure(3, weight=1)

        tree = ttk.LabelFrame(self, text="Folder tree", padding=8)
        tree.grid(row=0, column=0, sticky="ew")
        tree.columnconfigure(1, weight=1)
        self._dest = Field(tree, 0, "Create in folder")
        ttk.Button(tree, text="Browse...", command=self._on_browse).grid(row=0, column=2, padx=(8, 0))
        ttk.Button(tree, text="Create folders", command=self._on_create_tree).grid(row=0, column=3, padx=(8, 0))

        self._classes = Table(
            self,
            (("class_id", "Class", 80), ("folder", "Folder", 320), ("scope", "Contents", 420)),
            height=10,
            stretch=("scope",),
        )
        self._classes.grid(row=1, column=0, sticky="nsew", pady=(8, 0))

        form = ttk.LabelFrame(self, text="Assign the selected class to an inventory document", padding=8)
        form.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        form.columnconfigure(1, weight=1)
        self._doc_id = Field(form, 0, "Doc id (see Review > Inventory)", width=16)
        self._reviewer = Field(form, 1, "Reviewer", width=24)
        self._reason = Field(form, 2, "Reason")
        ttk.Button(form, text="Assign class", command=self._on_assign).grid(row=3, column=1, sticky="e", pady=(8, 0))

        records = ttk.Frame(self)
        records.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        records.columnconfigure(0, weight=1)
        records.rowconfigure(1, weight=1)
        bar = ttk.Frame(records)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(bar, text="Show").pack(side="left")
        self._view = ttk.Combobox(bar, state="readonly", width=16, values=_VIEWS)
        self._view.current(0)
        self._view.pack(side="left", padx=(4, 8))
        self._view.bind("<<ComboboxSelected>>", lambda _e: self._refresh_records())
        ttk.Button(bar, text="Refresh", command=self._refresh_records).pack(side="left")
        self._records = Table(
            records,
            (
                ("doc_id", "Doc", 80),
                ("class_id", "Class", 80),
                ("previous", "Previous", 80),
                ("reviewer", "Reviewer", 100),
                ("reason", "Reason", 260),
                ("assigned", "Assigned", 140),
            ),
            height=6,
            stretch=("reason",),
        )
        self._records.grid(row=1, column=0, sticky="nsew")

    def refresh(self) -> None:
        session = self._shell.session
        if session is not None and not self._reviewer.get():
            self._reviewer.set(session.user.username)
        self._refresh_classes()
        self._refresh_records()

    # --- handlers: one interface call each --------------------------------- #

    def _refresh_classes(self) -> None:
        self._classes.fill((), lambda r: r)
        session = self._shell.session
        if session is None:
            return
        try:
            rows = self._registry.classes(session)
        except AppError as exc:
            self._fail(exc)
            return
        self._classes.fill(rows, self._format_class)

    def _refresh_records(self) -> None:
        self._records.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        read = self._filing.history if self._view.get() == _VIEWS[1] else self._filing.assignments
        try:
            rows = read(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._records.fill(rows, self._format_assignment)

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose where to create the class folders")
        if chosen:
            self._dest.set(chosen)

    def _on_create_tree(self) -> None:
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return
        dest = self._dest.get()
        if not dest:
            self._status("Choose a folder to create the class folders in.")
            return
        try:
            report = self._filing.create_tree(session, dest)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(
            f"Class folders in {report.dest_folder}: {len(report.created)} created, "
            f"{len(report.existing)} already there."
        )

    def _on_assign(self) -> None:
        context = self._context()
        if context is None:
            return
        chosen: DocClass | None = self._classes.first_selected()
        if chosen is None:
            self._status("Select a class first.")
            return
        doc_id = self._doc_id.get()
        if not doc_id:
            self._status("Enter the doc id.")
            return
        session, case_id = context
        try:
            entry = self._filing.assign(
                session, case_id, doc_id, chosen.class_id, self._reviewer.get(), self._reason.get()
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._doc_id.clear()
        self._reason.clear()
        self._refresh_records()
        self._status(f"Filed {entry.doc_id} under {entry.class_id} ({chosen.relative_path}).")

    # --- rendering ---------------------------------------------------------- #

    @staticmethod
    def _format_class(c: DocClass) -> tuple[str, str, str]:
        return (c.class_id, c.relative_path, c.scope)

    @staticmethod
    def _format_assignment(a: ClassAssignment) -> tuple[str, ...]:
        return (a.doc_id, a.class_id, a.previous_class_id, a.reviewer, a.reason, fmt_dt(a.assigned_at))
