"""Intake tab: run Phase 1 over a folder of originals and list the inventory."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import (
    INTAKE_PHASE_HASH,
    INTAKE_PHASE_OCR_GATE,
    INTAKE_PHASE_WALK,
    AppError,
    FileIntake,
    FileRecord,
    IntakeBatch,
    SourceContext,
)

from src.ui.screens.base import Screen, Shell, Table, fmt_dt

_PHASES = {INTAKE_PHASE_WALK: "Walking", INTAKE_PHASE_HASH: "Hashing", INTAKE_PHASE_OCR_GATE: "OCR gate"}


class IntakeScreen(Screen):
    title = "Intake"

    def __init__(self, parent: tk.Misc, shell: Shell, intake: FileIntake) -> None:
        self._intake = intake
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        ttk.Label(self, text="Originals folder").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 8))
        row = ttk.Frame(self)
        row.grid(row=0, column=1, sticky="ew", pady=4)
        row.columnconfigure(0, weight=1)
        self._folder = ttk.Entry(row)
        self._folder.grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="Browse...", command=self._on_browse).grid(row=0, column=1, padx=(8, 16))
        ttk.Label(row, text="Source").grid(row=0, column=2)
        self._source = ttk.Combobox(row, state="readonly", width=16, values=[s.value for s in SourceContext])
        self._source.set(SourceContext.LOCAL_DISK.value)
        self._source.grid(row=0, column=3, padx=(4, 16))
        ttk.Button(row, text="Run intake", command=self._on_intake).grid(row=0, column=4)

        self._batch_summary = ttk.Label(self, text="", justify="left")
        self._batch_summary.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 4))

        box = ttk.LabelFrame(self, text="File inventory", padding=8)
        box.grid(row=2, column=0, columnspan=2, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self._files = Table(
            box,
            (
                ("file_id", "File ID", 80),
                ("filename", "Original filename", 260),
                ("medium", "Medium", 90),
                ("queue", "Queue", 90),
                ("size", "Bytes", 80),
                ("sha256", "SHA-256", 200),
            ),
            height=12,
            stretch=("filename", "sha256"),
        )
        self._files.grid(row=0, column=0, sticky="nsew")
        ttk.Button(box, text="Refresh", command=self.refresh).grid(row=1, column=0, sticky="e", pady=(8, 0))

    def refresh(self) -> None:
        self._batch_summary.configure(text="")
        self._refresh_files()

    # --- handlers ----------------------------------------------------------- #

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose the folder of originals")
        if chosen:
            self._folder.delete(0, "end")
            self._folder.insert(0, chosen)

    def _on_intake(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        folder = self._folder.get().strip()
        if not folder:
            self._status("Choose the folder of originals to take in.")
            return
        source = SourceContext(self._source.get())
        try:
            batch = self._intake.intake(session, case_id, folder, source, on_progress=self._progress(_PHASES))
        except AppError as exc:
            self._fail(exc)
            return
        self._batch_summary.configure(text=self._format_batch(batch))
        self._status(f"Intake complete: {batch.files_new} new, {batch.files_updated} already known.")
        self._refresh_files()

    def _refresh_files(self) -> None:
        self._files.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._intake.files(session, case_id, limit=500)
        except AppError as exc:
            self._fail(exc)
            return
        self._files.fill(rows, self._format_file_row)

    # --- rendering ---------------------------------------------------------- #

    @staticmethod
    def _format_batch(b: IntakeBatch) -> str:
        return (
            f"Batch {b.batch_id} at {fmt_dt(b.finished_at)}: {b.files_seen} file(s) seen, {b.files_new} new, "
            f"{b.files_updated} already known, {b.files_deferred} deferred, "
            f"{b.files_ocr_problem} OCR problem(s).  Root: {b.root}"
        )

    @staticmethod
    def _format_file_row(r: FileRecord) -> tuple[str, str, str, str, str, str]:
        return (r.file_id, r.original_filename, r.medium.value, r.phase2_status.value, f"{r.byte_size:,}", r.sha256)
