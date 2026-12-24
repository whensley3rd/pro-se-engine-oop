"""The Projection tab: descriptive copies of reviewed documents."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import AppError, ProjectedFile, ProjectionState, Projector

from src.ui.screens.base import Field, Screen, Shell, Table


class ProjectionScreen(Screen):
    title = "Projection"

    def __init__(self, parent: tk.Misc, shell: Shell, projector: Projector) -> None:
        self._projector = projector
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        form = ttk.Frame(self)
        form.grid(row=0, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)
        self._dest = Field(form, 0, "Copy into folder")
        ttk.Button(form, text="Browse...", command=self._on_browse).grid(row=0, column=2, padx=(8, 0))
        bar = ttk.Frame(form)
        bar.grid(row=1, column=1, sticky="e", pady=8)
        ttk.Button(bar, text="Preview", command=lambda: self._run(False)).pack(side="left")
        ttk.Button(bar, text="Make copies", command=lambda: self._run(True)).pack(side="left", padx=(8, 0))
        self._files = Table(
            self,
            (("doc_id", "Doc", 80), ("state", "State", 90), ("target", "Copy", 460)),
            height=10,
            stretch=("target",),
        )
        self._files.grid(row=1, column=0, sticky="nsew")

    def refresh(self) -> None:
        self._files.fill((), self._format)

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose where to make the named copies")
        if chosen:
            self._dest.set(chosen)

    def _run(self, commit: bool) -> None:
        context = self._context()
        if context is None:
            return
        self._files.fill((), self._format)
        try:
            report = self._projector.project(*context, self._dest.get(), commit=commit)
        except AppError as exc:
            self._fail(exc)
            return
        self._files.fill(report.files, self._format)
        count = {state: sum(f.state is state for f in report.files) for state in ProjectionState}
        verb = "copied" if report.committed else "to copy"
        self._status(
            f"{count[ProjectionState.NEW]} {verb}, {count[ProjectionState.PRESENT]} already there, "
            f"{count[ProjectionState.CONFLICT]} name conflicts, {count[ProjectionState.MISSING]} originals missing or changed."
        )

    @staticmethod
    def _format(f: ProjectedFile) -> tuple[str, str, str]:
        return (f.doc_id, f.state.value, f.target)
