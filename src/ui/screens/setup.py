"""Setup tab: is this computer ready, and what does the debug log say.

The checker takes no session by contract (it exists to diagnose a machine
where nothing else works yet), so this tab works whether or not a case is
selected.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import (
    DEFAULT_DEBUG_BROWSER_URL,
    DEFAULT_LOG_TAIL_LINES,
    CheckId,
    CheckResult,
    CheckStatus,
    SetupChecker,
)

from src.ui.screens.base import Field, Screen, Shell, Table, fmt_dt, parse_int

_CHECK_NAMES = {
    CheckId.CHROME: "Chrome",
    CheckId.DEBUG_BROWSER: "Debug browser",
    CheckId.TESSERACT: "Tesseract OCR",
    CheckId.GHOSTSCRIPT: "Ghostscript",
    CheckId.DOCUMENTS_FOLDER: "Documents folder",
    CheckId.DATABASE: "Saved data",
}
_STATUS_NAMES = {
    CheckStatus.OK: "OK",
    CheckStatus.NOT_CONFIGURED: "Not configured",
    CheckStatus.MISSING: "Missing",
    CheckStatus.UNREACHABLE: "Unreachable",
    CheckStatus.ERROR: "Error",
}


class SetupScreen(Screen):
    title = "Setup"

    def __init__(self, parent: tk.Misc, shell: Shell, checker: SetupChecker) -> None:
        self._checker = checker
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.rowconfigure(3, weight=1)

        inputs = ttk.LabelFrame(self, text="Checks", padding=8)
        inputs.grid(row=0, column=0, sticky="ew")
        inputs.columnconfigure(1, weight=1)
        ttk.Label(inputs, text="Documents folder").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=2)
        self._documents = ttk.Entry(inputs)
        self._documents.grid(row=0, column=1, sticky="ew", pady=2)
        ttk.Button(inputs, text="Browse...", command=self._on_browse).grid(row=0, column=2, padx=(8, 0))
        self._debug_url = Field(inputs, 1, "Debug browser URL")
        self._debug_url.set(DEFAULT_DEBUG_BROWSER_URL)
        ttk.Button(inputs, text="Run checks", command=self._on_run_checks).grid(row=2, column=1, sticky="e", pady=(8, 0))

        results = ttk.LabelFrame(self, text="Results", padding=8)
        results.grid(row=1, column=0, sticky="nsew", pady=8)
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1)
        self._results = Table(
            results,
            (
                ("check", "Requirement", 140),
                ("required", "Required", 70),
                ("status", "Status", 110),
                ("location", "Found at", 300),
                ("error", "Error", 300),
            ),
            height=7,
            stretch=("location", "error"),
        )
        self._results.grid(row=0, column=0, sticky="nsew")
        self._ready = ttk.Label(results, text="Checks not run yet.")
        self._ready.grid(row=1, column=0, sticky="w", pady=(8, 0))

        log_inputs = ttk.Frame(self)
        log_inputs.grid(row=2, column=0, sticky="ew")
        log_inputs.columnconfigure(1, weight=1)
        self._max_lines = Field(log_inputs, 0, "Log lines to show", width=8)
        self._max_lines.set(str(DEFAULT_LOG_TAIL_LINES))
        ttk.Button(log_inputs, text="Load diagnostics", command=self._on_diagnostics).grid(row=0, column=2, padx=(8, 0))

        log = ttk.LabelFrame(self, text="Diagnostics", padding=8)
        log.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        log.columnconfigure(0, weight=1)
        log.rowconfigure(1, weight=1)
        self._facts = ttk.Label(log, text="", justify="left", wraplength=820)
        self._facts.grid(row=0, column=0, sticky="w")
        self._log = tk.Text(log, height=10, wrap="none", state="disabled")
        self._log.grid(row=1, column=0, sticky="nsew", pady=(4, 0))
        bar = ttk.Scrollbar(log, orient="vertical", command=self._log.yview)
        bar.grid(row=1, column=1, sticky="ns")
        self._log.configure(yscrollcommand=bar.set)

    def refresh(self) -> None:
        self._run_checks(announce=False)

    # --- handlers: one interface call each --------------------------------- #

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose the documents folder")
        if chosen:
            self._documents.delete(0, "end")
            self._documents.insert(0, chosen)

    def _on_run_checks(self) -> None:
        self._run_checks(announce=True)

    def _run_checks(self, announce: bool) -> None:
        """Probe and render; the status bar is only touched when the human asked."""
        url = self._debug_url.get() or DEFAULT_DEBUG_BROWSER_URL
        report = self._checker.run_checks(documents_folder=self._documents.get().strip(), debug_browser_url=url)
        self._results.fill(report.results, self._format_result)
        missing = [_CHECK_NAMES[r.check] for r in report.results if r.required and not r.ok]
        if report.ready:
            self._ready.configure(text=f"Ready. Checked {fmt_dt(report.checked_at)}.")
        else:
            self._ready.configure(text=f"Not ready: {', '.join(missing)}. Checked {fmt_dt(report.checked_at)}.")
        if announce:
            self._status("Ready." if report.ready else f"Not ready: {', '.join(missing)}.")

    def _on_diagnostics(self) -> None:
        try:
            max_lines = parse_int(self._max_lines.get(), DEFAULT_LOG_TAIL_LINES)
        except ValueError:
            self._status("Log lines must be a whole number.")
            return
        d = self._checker.diagnostics(max_lines=max_lines)
        build = "packaged build" if d.frozen_build else "source checkout"
        error = f"  Log could not be read: {d.log_error}" if d.log_error else ""
        self._facts.configure(
            text=f"Version {d.app_version} ({build}), generated {fmt_dt(d.generated_at)}. Log: {d.log_path or 'none'}.{error}"
        )
        self._log.configure(state="normal")
        self._log.delete("1.0", "end")
        self._log.insert("1.0", "\n".join(d.log_tail))
        self._log.configure(state="disabled")
        self._status(f"Loaded {len(d.log_tail)} log line(s).")

    # --- rendering ---------------------------------------------------------- #

    @staticmethod
    def _format_result(r: CheckResult) -> tuple[str, ...]:
        return (_CHECK_NAMES[r.check], "yes" if r.required else "no", _STATUS_NAMES[r.status], r.location, r.error)

    def log_text(self) -> str:
        return self._log.get("1.0", "end-1c")
