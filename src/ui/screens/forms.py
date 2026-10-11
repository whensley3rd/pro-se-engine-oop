"""Forms tab: download AOC forms or a county's local rules into a folder."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import (
    FORMS_PHASE_DOCUMENT,
    FORMS_PHASE_LISTING,
    NC_COUNTIES,
    AppError,
    FormsDownloader,
    FormsDownloadReport,
    FormsListing,
)

from src.ui.screens.base import Screen, Shell, Table, fmt_dt

_LISTINGS = {"AOC forms (statewide)": FormsListing.AOC_FORMS, "Local rules and forms (by county)": FormsListing.LOCAL_RULES}
_PHASES = {FORMS_PHASE_LISTING: "Reading listing", FORMS_PHASE_DOCUMENT: "Downloading"}


class FormsScreen(Screen):
    title = "Forms"

    def __init__(self, parent: tk.Misc, shell: Shell, forms: FormsDownloader) -> None:
        self._forms = forms
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        box = ttk.LabelFrame(self, text="Download", padding=8)
        box.grid(row=0, column=0, sticky="ew")
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text="Listing").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=2)
        self._listing = ttk.Combobox(box, state="readonly", values=list(_LISTINGS))
        self._listing.current(0)
        self._listing.grid(row=0, column=1, sticky="ew", pady=2)
        ttk.Label(box, text="County (local rules only; blank = every county)").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=2)
        self._county = ttk.Combobox(box, values=("",) + NC_COUNTIES)
        self._county.grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(box, text="Destination folder").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=2)
        self._dest = ttk.Entry(box)
        self._dest.grid(row=2, column=1, sticky="ew", pady=2)
        ttk.Button(box, text="Browse...", command=self._on_browse).grid(row=2, column=2, padx=(8, 0))
        ttk.Button(box, text="Download", command=self._on_download).grid(row=3, column=1, sticky="e", pady=(8, 0))
        ttk.Label(
            box,
            text="Reference PDFs only: nothing downloaded here enters intake or the inventory. "
            "A file already in the folder is left alone.",
            wraplength=820,
            justify="left",
        ).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))

        self._report = ttk.Label(self, text="", justify="left", wraplength=820)
        self._report.grid(row=1, column=0, sticky="w", pady=8)

        done = ttk.LabelFrame(self, text="Downloads this session", padding=8)
        done.grid(row=2, column=0, sticky="nsew")
        done.columnconfigure(0, weight=1)
        done.rowconfigure(0, weight=1)
        self._reports = Table(
            done,
            (
                ("finished", "Finished", 140),
                ("listing", "Listing", 110),
                ("county", "County", 110),
                ("listed", "Listed", 60),
                ("downloaded", "Downloaded", 90),
                ("skipped", "Skipped", 70),
                ("failed", "Failed", 300),
                ("dest", "Folder", 240),
            ),
            height=6,
            stretch=("failed",),
        )
        self._reports.grid(row=0, column=0, sticky="nsew")
        self._history: list[FormsDownloadReport] = []

    def refresh(self) -> None:
        case_id = self._shell.case_id
        self._reports.fill([r for r in self._history if r.case_id == case_id], self._format_report)

    # --- handlers: one interface call each --------------------------------- #

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose the folder to download forms into")
        if chosen:
            self._dest.delete(0, "end")
            self._dest.insert(0, chosen)

    def _on_download(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        listing = _LISTINGS[self._listing.get()]
        dest = self._dest.get().strip()
        if not dest:
            self._status("Choose the destination folder first.")
            return
        try:
            report = self._forms.download(
                session, case_id, listing, dest, county=self._county.get().strip(), on_progress=self._progress(_PHASES)
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._history.insert(0, report)
        failed = f"  Failed: {', '.join(report.failed)}" if report.failed else ""
        self._report.configure(
            text=f"{report.listed} listed, {report.downloaded} downloaded, {report.skipped} already present, "
            f"{len(report.failed)} failed.{failed}"
        )
        self._status(f"Download complete: {report.downloaded} saved, {report.skipped} skipped, {len(report.failed)} failed.")
        self.refresh()

    # --- rendering ---------------------------------------------------------- #

    @staticmethod
    def _format_report(r: FormsDownloadReport) -> tuple[str, ...]:
        return (
            fmt_dt(r.finished_at),
            r.listing.value,
            r.county,
            str(r.listed),
            str(r.downloaded),
            str(r.skipped),
            ", ".join(r.failed),
            r.dest_folder,
        )
