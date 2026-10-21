"""The classifier pause dialog.

Shows one ``PausePayload`` in the order SCANNER_OPERATING_RULES section 3
prescribes and offers exactly the three resolutions of section 4 that a
human may answer from here: Skip, Reload, Abort. An optional rule editor is
not a resolution; after closing it, the human must still answer Reload.

The dialog never continues on its own: closing the window resolves nothing
and leaves the run paused, and a resolution that pauses the run again simply
re-renders the next payload in place.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from contracts import PausePayload, PauseReason, Resolution

from src.ui.widgets import Table

#: What a resolution returns: the next pause to show, or ``None`` to close.
Resolver = Callable[[Resolution], "PausePayload | None"]

_BUTTONS: tuple[tuple[Resolution, str], ...] = (
    (Resolution.SKIP, "Skip"),
    (Resolution.RELOAD, "Reload"),
    (Resolution.ABORT, "Abort"),
)


def describe_reason(p: PausePayload) -> str:
    """The pause reason in plain words (section 3, item 7)."""
    if p.reason is PauseReason.NO_RULE_MATCHED:
        return "No existing rule matched."
    if p.reason is PauseReason.CONFLICT:
        return f"Rules {', '.join(p.conflicting_rule_ids)} all matched; a human must disambiguate."
    if p.reason is PauseReason.INCOMPLETE:
        return f"One rule matched but required field(s) could not be extracted: {', '.join(p.missing_fields)}."
    pages = "?" if p.pages is None else str(p.pages)
    return f"OCR text is {p.ocr_char_count:,} chars across {pages} page(s); likely a scan failure."


class PauseDialog(tk.Toplevel):
    """Modal view of a pause. ``resolve`` is called with the chosen resolution
    and returns the next payload to show, or ``None`` when the run moved on
    (complete, aborted) or the caller wants the dialog closed."""

    def __init__(
        self, parent: tk.Misc, payload: PausePayload, resolve: Resolver,
        author: Callable[[tk.Misc], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._resolve = resolve
        self._author = author
        self._editing = False
        self.payload = payload
        self.left_paused = False
        self.title("Classifier paused")
        self.minsize(720, 560)
        self.protocol("WM_DELETE_WINDOW", self.leave_paused)
        self._build()
        self.render(payload)

    # --- layout (section 3 order) ------------------------------------------ #

    def _build(self) -> None:
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        f.rowconfigure(3, weight=3)
        f.rowconfigure(4, weight=1)
        f.rowconfigure(5, weight=1)

        self._file = self._row(f, 0, "1. File")
        self._medium = self._row(f, 1, "2. Medium")
        self._ocr = self._row(f, 2, "3. OCR / text")

        ttk.Label(f, text="4. Text").grid(row=3, column=0, sticky="nw", pady=2)
        text_box = ttk.Frame(f)
        text_box.grid(row=3, column=1, sticky="nsew", pady=2)
        text_box.columnconfigure(0, weight=1)
        text_box.rowconfigure(0, weight=1)
        self._text = tk.Text(text_box, wrap="none", height=12, font=("Courier New", 9))
        self._text.grid(row=0, column=0, sticky="nsew")
        ybar = ttk.Scrollbar(text_box, orient="vertical", command=self._text.yview)
        ybar.grid(row=0, column=1, sticky="ns")
        xbar = ttk.Scrollbar(text_box, orient="horizontal", command=self._text.xview)
        xbar.grid(row=1, column=0, sticky="ew")
        self._text.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set, state="disabled")

        ttk.Label(f, text="5. Rule diagnostics").grid(row=4, column=0, sticky="nw", pady=2)
        self._diagnostics = Table(
            f,
            (("rule", "Rule", 160), ("matched", "Matched", 80), ("missing", "Missing terms", 300), ("forbidden", "Forbidden hit", 140)),
            height=4,
            stretch=("missing",),
        )
        self._diagnostics.grid(row=4, column=1, sticky="nsew", pady=2)

        ttk.Label(f, text="6. Hints (display only)").grid(row=5, column=0, sticky="nw", pady=2)
        self._hints = Table(f, (("feature", "Text feature", 300), ("types", "May indicate", 300)), height=3, stretch=("types",))
        self._hints.grid(row=5, column=1, sticky="nsew", pady=2)

        self._reason = self._row(f, 6, "7. Why it paused")

        buttons = ttk.Frame(f)
        buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        buttons.columnconfigure(0, weight=1)
        ttk.Label(buttons, text="Closing this window leaves the run paused.").grid(row=0, column=0, sticky="w")
        self._buttons: list[ttk.Button] = []
        for column, (resolution, label) in enumerate(_BUTTONS, start=1):
            button = ttk.Button(buttons, text=label, command=lambda r=resolution: self.choose(r))
            button.grid(row=0, column=column, padx=(8, 0))
            self._buttons.append(button)
        self._author_button = ttk.Button(buttons, text="Create rule...", command=self.author_rule)
        if self._author is not None:
            self._author_button.grid(row=1, column=0, sticky="w", pady=(8, 0))

    @staticmethod
    def _row(parent: ttk.Frame, row: int, label: str) -> ttk.Label:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="nw", pady=2, padx=(0, 8))
        value = ttk.Label(parent, text="", justify="left", wraplength=560)
        value.grid(row=row, column=1, sticky="w", pady=2)
        return value

    # --- rendering ---------------------------------------------------------- #

    def render(self, p: PausePayload) -> None:
        self.payload = p
        self._file.configure(
            text=f"{p.file_id}  ({p.original_filename})   file {p.position} of {p.total}, {p.active_rule_count} active rule(s)"
        )
        self._medium.configure(text=p.medium.value)
        pages = "?" if p.pages is None else str(p.pages)
        self._ocr.configure(text=f"{p.ocr_char_count:,} characters, {pages} page(s), quality {p.ocr_quality_status.value}")
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        for page_no, page in enumerate(p.text_pages, start=1):
            if len(p.text_pages) > 1:
                self._text.insert("end", f"--- page {page_no} ---\n")
            for line_no, line in enumerate(page.splitlines() or [""], start=1):
                self._text.insert("end", f"{line_no:4d}  {line}\n")
        if not p.text_pages:
            self._text.insert("end", "(no text available)\n")
        self._text.configure(state="disabled")
        self._diagnostics.fill(
            p.diagnostics,
            lambda d: (d.rule_id, f"{d.matched_terms}/{d.total_terms}", ", ".join(d.missing_terms), d.forbidden_hit or ""),
        )
        self._hints.fill(p.hints, lambda h: (h.feature, ", ".join(h.doc_types)))
        self._reason.configure(text=describe_reason(p))
        self._author_button.configure(
            state="normal" if p.reason in (PauseReason.NO_RULE_MATCHED, PauseReason.INCOMPLETE) else "disabled",
        )

    def author_rule(self) -> None:
        if self._author is None or self._editing or self.payload.reason not in (
            PauseReason.NO_RULE_MATCHED, PauseReason.INCOMPLETE,
        ):
            return
        self._editing = True
        for button in self._buttons:
            button.configure(state="disabled")
        self._author_button.configure(state="disabled")
        try:
            self._author(self)
        finally:
            self._editing = False
            if self.winfo_exists():
                for button in self._buttons:
                    button.configure(state="normal")
                self.render(self.payload)
                self.grab_set()

    # --- the only three ways out that resolve anything ---------------------- #

    def choose(self, resolution: Resolution) -> None:
        if self._editing:
            return
        following = self._resolve(resolution)
        if following is None:
            self.destroy()
        else:
            self.render(following)

    def leave_paused(self) -> None:
        """Close without resolving; the run stays paused."""
        if self._editing:
            return
        self.left_paused = True
        self.destroy()

    def show(self) -> None:
        """Run modally until the dialog closes."""
        self.transient(self.master)  # type: ignore[arg-type]
        self.grab_set()
        self.wait_window(self)
