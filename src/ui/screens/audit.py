"""The Audit tab: draw a random sample of records to check by hand."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import AppError, AuditItem, AuditSampler

from src.ui.screens.base import Field, Screen, Shell, Table, parse_int


class AuditScreen(Screen):
    title = "Audit"

    def __init__(self, parent: tk.Misc, shell: Shell, audit: AuditSampler) -> None:
        self._audit = audit
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        form = ttk.Frame(self)
        form.grid(row=0, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)
        self._size = Field(form, 0, "Records per phase", width=8)
        self._size.set("10")
        self._seed = Field(form, 1, "Seed (blank = new)", width=14)
        self._run = Field(form, 2, "Run id (blank = all)", width=14)
        self._dest = Field(form, 3, "Save report in folder")
        ttk.Button(form, text="Browse...", command=self._on_browse).grid(row=3, column=2, padx=(8, 0))
        ttk.Button(form, text="Draw sample", command=self._on_sample).grid(row=4, column=1, sticky="e", pady=8)
        self._items = Table(
            self,
            (
                ("phase", "Phase", 80), ("record", "Record", 90), ("file", "File", 80),
                ("name", "Filename", 260), ("doc_type", "Doc type", 140), ("detail", "Detail", 120),
            ),
            height=10,
            stretch=("name",),
        )
        self._items.grid(row=1, column=0, sticky="nsew")

    def refresh(self) -> None:
        self._items.fill((), self._format)

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose where to save the audit report")
        if chosen:
            self._dest.set(chosen)

    def _on_sample(self) -> None:
        context = self._context()
        if context is None:
            return
        self._items.fill((), self._format)
        try:
            size = parse_int(self._size.get())
            seed = parse_int(self._seed.get()) if self._seed.get() else None
        except ValueError:
            self._status("Records per phase and seed must be whole numbers.")
            return
        try:
            report = self._audit.sample(
                *context, size=size, seed=seed, run_id=self._run.get(), dest_folder=self._dest.get()
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._items.fill(report.items, self._format)
        saved = f" Saved {report.report_path}." if report.report_path else ""
        self._status(f"{len(report.items)} records, seed {report.seed}.{saved}")

    @staticmethod
    def _format(i: AuditItem) -> tuple[str, ...]:
        return (i.phase.value, i.record_id, i.file_id, i.filename, i.doc_type, i.detail)
