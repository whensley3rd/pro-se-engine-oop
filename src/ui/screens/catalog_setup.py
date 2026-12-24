"""The Catalog setup tab: the case vocabulary and its rules."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import AppError, DryRunReport, Rule, RuleLibrary, VocabularyEntry, Vocabulary

from src.ui.screens.base import Field, Screen, Shell, Table, fmt_date


class CatalogSetupScreen(Screen):
    title = "Catalog setup"

    def __init__(self, parent: tk.Misc, shell: Shell, vocabulary: Vocabulary, rules: RuleLibrary) -> None:
        self._vocabulary = vocabulary
        self._rules = rules
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=2)
        self.rowconfigure(2, weight=1)

        self._values = Table(
            self,
            (("field", "Field", 140), ("value", "Value", 180), ("definition", "Definition", 260),
             ("state", "Deprecated", 180)),
            height=6,
            stretch=("definition",),
        )
        self._values.grid(row=0, column=0, sticky="nsew")
        form = ttk.LabelFrame(self, text="Vocabulary (bulk rename: deprecate, then use Recatalog)", padding=8)
        form.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        form.columnconfigure(1, weight=1)
        self._field = Field(form, 0, "Field", width=24)
        self._value = Field(form, 1, "New value", width=24)
        self._text = Field(form, 2, "Definition / reason")
        bar = ttk.Frame(form)
        bar.grid(row=3, column=1, sticky="e", pady=(8, 0))
        ttk.Button(bar, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(bar, text="Add value", command=self._on_add).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Deprecate selected", command=self._on_deprecate).pack(side="left", padx=(8, 0))

        self._list = Table(
            self,
            (("rule", "Rule", 220), ("doc_type", "Doc type", 160), ("version", "Version", 70), ("status", "Status", 90)),
            height=5,
            stretch=("rule",),
        )
        self._list.grid(row=2, column=0, sticky="nsew", pady=(8, 0))
        actions = ttk.Frame(self)
        actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        actions.columnconfigure(1, weight=1)
        self._why = Field(actions, 0, "Retirement reason")
        ttk.Button(actions, text="Dry-run", command=self._on_dry_run).grid(row=0, column=2, padx=(8, 0))
        ttk.Button(actions, text="Activate", command=self._on_activate).grid(row=0, column=3, padx=(8, 0))
        ttk.Button(actions, text="Retire", command=self._on_retire).grid(row=0, column=4, padx=(8, 0))

    def refresh(self) -> None:
        self._refresh_values()
        self._refresh_rules()

    def _refresh_values(self) -> None:
        self._values.fill((), self._format_value)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._vocabulary.entries(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._values.fill(rows, self._format_value)

    def _refresh_rules(self) -> None:
        self._list.fill((), self._format_rule)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._rules.rules(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._list.fill(rows, self._format_rule)

    def _on_add(self) -> None:
        context = self._context()
        if context is None:
            return
        try:
            entry = self._vocabulary.add_value(
                *context, self._field.get(), self._value.get(), self._text.get(), context[0].user.username
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._value.clear()
        self._text.clear()
        self._refresh_values()
        self._status(f"Added {entry.value} to {entry.field_name}.")

    def _on_deprecate(self) -> None:
        context = self._context()
        if context is None:
            return
        chosen: VocabularyEntry | None = self._values.first_selected()
        if chosen is None or not self._text.get():
            self._status("Select a value and enter the reason.")
            return
        try:
            entry = self._vocabulary.deprecate(
                *context, chosen.field_name, chosen.value, self._text.get(), context[0].user.username
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._text.clear()
        self._refresh_values()
        self._status(f"Deprecated {entry.value}.")

    def _on_dry_run(self) -> None:
        context = self._context()
        chosen: Rule | None = self._list.first_selected()
        if context is None or chosen is None:
            self._status("Select a rule first.")
            return
        try:
            report: DryRunReport = self._rules.dry_run(*context, chosen.rule_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(
            f"{report.rule_id} v{report.version}: {len(report.matches)} of {report.files_checked} files match, "
            f"{report.new_conflicts} new conflicts."
        )

    def _on_activate(self) -> None:
        context = self._context()
        chosen: Rule | None = self._list.first_selected()
        if context is None or chosen is None:
            self._status("Select a rule first.")
            return
        try:
            rule = self._rules.activate(*context, chosen.rule_id, context[0].user.username)
        except AppError as exc:
            self._fail(exc)
            return
        self._refresh_rules()
        self._status(f"Activated {rule.rule_id} v{rule.version}.")

    def _on_retire(self) -> None:
        context = self._context()
        chosen: Rule | None = self._list.first_selected()
        if context is None or chosen is None or not self._why.get():
            self._status("Select a rule and enter the reason.")
            return
        try:
            rule = self._rules.retire(*context, chosen.rule_id, context[0].user.username, self._why.get())
        except AppError as exc:
            self._fail(exc)
            return
        self._why.clear()
        self._refresh_rules()
        self._status(f"Retired {rule.rule_id}.")

    @staticmethod
    def _format_value(v: VocabularyEntry) -> tuple[str, str, str, str]:
        state = f"{fmt_date(v.deprecated_date)} {v.deprecated_reason}" if v.deprecated else ""
        return (v.field_name, v.value, v.definition, state)

    @staticmethod
    def _format_rule(r: Rule) -> tuple[str, str, str, str]:
        return (r.rule_id, r.definition.doc_type, str(r.version), r.status.value)
