"""Case settings: parse inputs, persist through CaseRegistry and render."""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from contracts import AppError, CaseRegistry, CaseSettings, Session

from src.ui.screens.base import Field, Screen, Shell

_TEMPLATE_FIELDS = (
    ("plaintiff_name", "Plaintiff name", "First Last"),
    ("defendant_name", "Defendant name", "First Last"),
    ("plaintiff_counsel", "Plaintiff counsel", "First Last"),
    ("plaintiff_firm", "Plaintiff firm", "Firm name"),
    ("defendant_counsel", "Defendant counsel", "First Last"),
    ("defendant_firm", "Defendant firm", "Firm name"),
    ("judge_name", "Judge name", "First Last"),
    ("case_no", "Case number for matching", "20CVD006144-590"),
)
_NUMBER_FIELDS = (
    ("confidence_threshold", "Confidence (0–1)", float),
    ("ocr_empty_text_threshold", "OCR empty-text threshold", int),
    ("ocr_low_text_threshold", "OCR low-text threshold", int),
    ("ocr_low_text_per_page_threshold", "OCR low-text per page", int),
    ("first_pages_ocr_window", "First pages OCR window", int),
)


class _TemplateField(Field):
    """A visual hint that never becomes the entry's value."""

    def __init__(self, parent: tk.Misc, row: int, label: str, placeholder: str) -> None:
        super().__init__(parent, row, label, width=24)
        self._value = tk.StringVar(master=self.entry)
        self.entry.configure(textvariable=self._value)
        self._hint = ttk.Label(self.entry, text=placeholder, foreground="gray")
        self._hint.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self._value.trace_add("write", self._show_hint)
        self._show_hint()

    def _show_hint(self, *_args: str) -> None:
        if self._value.get():
            self._hint.place_forget()
        else:
            self._hint.place(x=4, rely=0.5, anchor="w")


class SettingsScreen(Screen):
    title = "Case settings"

    def __init__(self, parent: tk.Misc, shell: Shell, cases: CaseRegistry) -> None:
        self._cases = cases
        self._settings: CaseSettings | None = None
        self._loaded_context: tuple[Session, int] | None = None
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        templates = ttk.LabelFrame(self, text="Required template variables", padding=8)
        templates.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        templates.columnconfigure(1, weight=1)
        self._fields: dict[str, Field] = {}
        for row, (name, label, placeholder) in enumerate(_TEMPLATE_FIELDS):
            self._fields[name] = _TemplateField(templates, row, label, placeholder)
        ttk.Label(
            templates,
            text="Use display order: first name, then last name.\n"
            "All eight variables must be saved before classifying.",
            justify="left",
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(8, 0))

        options = ttk.Frame(self)
        options.grid(row=0, column=1, sticky="nsew")
        options.columnconfigure(0, weight=1)
        thresholds = ttk.LabelFrame(options, text="Thresholds", padding=8)
        thresholds.grid(row=0, column=0, sticky="ew")
        thresholds.columnconfigure(1, weight=1)
        for row, (name, label, _parse) in enumerate(_NUMBER_FIELDS):
            self._fields[name] = Field(thresholds, row, label, width=10)
        paths = ttk.LabelFrame(options, text="Paths and names", padding=8)
        paths.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        paths.columnconfigure(1, weight=1)
        self._fields["original_ledger_path"] = Field(paths, 0, "Original ledger", width=24)
        self._fields["working_ledger_path"] = Field(paths, 1, "Working ledger", width=24)
        self._fields["workspace_path"] = Field(paths, 2, "Workspace folder", width=24)
        self._fields["filename_template"] = Field(paths, 3, "Copy name template", width=24)

        actions = ttk.Frame(self)
        actions.grid(row=1, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self._save = ttk.Button(actions, text="Save settings", command=self._on_save, state="disabled")
        self._save.pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Reload settings", command=self.refresh).pack(side="left")

    def refresh(self) -> None:
        self._settings = None
        self._loaded_context = None
        self._save.state(["disabled"])
        for field in self._fields.values():
            field.clear()
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            settings = self._cases.settings(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._loaded_context = (session, case_id)
        self._render(settings)

    def _on_save(self) -> None:
        context = self._context()
        if context is None:
            return
        if context != self._loaded_context or self._settings is None:
            self._status("Reload settings for the selected case before saving.")
            return
        values = {name: self._fields[name].get() for name, _label, _hint in _TEMPLATE_FIELDS}
        values["original_ledger_path"] = self._fields["original_ledger_path"].get()
        for name in ("working_ledger_path", "workspace_path", "filename_template"):
            values[name] = self._fields[name].get()
        try:
            for name, label, parse in _NUMBER_FIELDS:
                values[name] = parse(self._fields[name].get())
        except ValueError:
            kind = "a number" if parse is float else "a whole number"
            self._status(f"{label} must be {kind}.")
            return
        session, case_id = context
        try:
            settings = self._cases.update_settings(session, case_id, replace(self._settings, **values))
        except AppError as exc:
            self._fail(exc)
            return
        self._render(settings)
        self._status("Case settings saved.")

    def _render(self, settings: CaseSettings) -> None:
        self._settings = settings
        for name, field in self._fields.items():
            field.set(str(getattr(settings, name)))
        self._save.state(["!disabled"])
