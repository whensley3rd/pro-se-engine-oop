"""Normalize tab: Phase 0 over a source folder, with the chain-of-custody manifest."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import AppError, ManifestEntry, Normalizer, NormalizeReport, NormalizeStep

from src.ui.screens.base import Screen, Shell, Table, fmt_dt

_PHASES = {
    NormalizeStep.FLATTEN.value: "Flattening",
    NormalizeStep.UNZIP.value: "Extracting",
    NormalizeStep.CONVERT.value: "Converting",
    NormalizeStep.OCR.value: "OCR",
    NormalizeStep.MANIFEST.value: "Recording",
}


class NormalizeScreen(Screen):
    title = "Normalize"

    def __init__(self, parent: tk.Misc, shell: Shell, normalizer: Normalizer) -> None:
        self._normalizer = normalizer
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        ttk.Label(self, text="Source folder").grid(row=0, column=0, sticky="w", pady=4, padx=(0, 8))
        row = ttk.Frame(self)
        row.grid(row=0, column=1, sticky="ew", pady=4)
        row.columnconfigure(0, weight=1)
        self._source = ttk.Entry(row)
        self._source.grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="Browse...", command=self._on_browse).grid(row=0, column=1, padx=(8, 16))
        ttk.Button(row, text="Normalize", command=self._on_normalize).grid(row=0, column=2)

        self._report = ttk.Label(self, text="", justify="left")
        self._report.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 4))

        box = ttk.LabelFrame(self, text="Manifest (chain of custody)", padding=8)
        box.grid(row=2, column=0, columnspan=2, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self._manifest = Table(
            box,
            (
                ("source", "Source", 280),
                ("step", "Last step", 80),
                ("output", "Normalized output", 280),
                ("notes", "Notes", 160),
                ("recorded", "Recorded", 140),
            ),
            height=12,
            stretch=("source", "output"),
        )
        self._manifest.grid(row=0, column=0, sticky="nsew")
        ttk.Button(box, text="Refresh", command=self.refresh).grid(row=1, column=0, sticky="e", pady=(8, 0))

    def refresh(self) -> None:
        self._report.configure(text="")
        self._refresh_manifest()

    # --- handlers ----------------------------------------------------------- #

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose the source folder to normalize")
        if chosen:
            self._source.delete(0, "end")
            self._source.insert(0, chosen)

    def _on_normalize(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        source = self._source.get().strip()
        if not source:
            self._status("Choose the source folder to normalize.")
            return
        try:
            report = self._normalizer.normalize(session, case_id, source, on_progress=self._progress(_PHASES))
        except AppError as exc:
            self._fail(exc)
            return
        self._report.configure(text=self._format_report(report))
        self._status(
            f"Normalized: {report.files_copied} copied, {report.files_converted} converted, "
            f"{report.files_ocred} OCRed, {report.files_passed_through} kept as-is, {report.files_skipped} skipped, "
            f"{report.files_unsupported} unsupported, "
            f"{len(report.failed_sources)} failed."
        )
        self._refresh_manifest()

    def _refresh_manifest(self) -> None:
        self._manifest.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._normalizer.manifest(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._manifest.fill(rows, self._format_entry)

    # --- rendering ---------------------------------------------------------- #

    @staticmethod
    def _format_report(r: NormalizeReport) -> str:
        failed = f"  Failed: {', '.join(r.failed_sources)}" if r.failed_sources else ""
        return (
            f"Run finished {fmt_dt(r.finished_at)}: {r.files_copied} copied, {r.archives_extracted} archive(s) extracted, "
            f"{r.files_converted} converted, {r.files_ocred} OCRed, "
            f"{r.files_passed_through} office/e-mail file(s) kept as-is, {r.files_skipped} skipped, "
            f"{r.files_unsupported} unsupported.  "
            f"Output: {r.normalized_root}{failed}"
        )

    @staticmethod
    def _format_entry(e: ManifestEntry) -> tuple[str, str, str, str, str]:
        return (e.source_path, e.last_step.value, e.output_path, e.notes, fmt_dt(e.recorded_at))
