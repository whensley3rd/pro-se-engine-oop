"""Human rule drafting against RuleAuthoring; no PDF or extraction logic."""

from __future__ import annotations

import base64
from dataclasses import replace
import tkinter as tk
from tkinter import ttk

from contracts import AppError, Session
from contracts.rule_authoring import ClickRuleDraft, ClickTarget, RuleAuthoring, RuleAuthoringError
from contracts.rules import RuleTerm
from contracts.vocab import MatchMode
from src.ui.errors import describe_error
from src.ui.widgets import Table


class _Rows(ttk.Frame):
    """Scrollable entry rows; values are parsed only when Save edits is chosen."""

    def __init__(self, parent, headings, choices, changed):
        super().__init__(parent)
        self._choices = choices
        self._changed = changed
        self.rows = []
        self._canvas = tk.Canvas(self, height=170, highlightthickness=0)
        self._canvas.pack(side="left", fill="both", expand=True)
        bar = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        bar.pack(side="right", fill="y")
        self._canvas.configure(yscrollcommand=bar.set)
        self._body = ttk.Frame(self._canvas)
        window = self._canvas.create_window(0, 0, window=self._body, anchor="nw")
        self._body.bind("<Configure>", lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        self._canvas.bind("<Configure>", lambda e: self._canvas.itemconfigure(window, width=e.width))
        for column, heading in enumerate(headings):
            ttk.Label(self._body, text=heading).grid(row=0, column=column, sticky="w")
            self._body.columnconfigure(column, weight=1)
        self._add = ttk.Button(self._body, text="Add row", command=self.add)
        self._add.grid(row=1, column=0, sticky="w")

    def add(self, values=None):
        variables = []
        widgets = []
        row = len(self.rows) + 1
        for column, options in enumerate(self._choices):
            var = tk.StringVar(value=values[column] if values else (options[0] if options else ""))
            if options is None:
                widget = ttk.Entry(self._body, textvariable=var, width=24)
            else:
                widget = ttk.Combobox(self._body, textvariable=var, values=options, state="readonly", width=18)
            widget.grid(row=row, column=column, sticky="ew", padx=(0, 4), pady=2)
            var.trace_add("write", lambda *_: self._changed())
            variables.append(var)
            widgets.append(widget)
        remove = ttk.Button(self._body, text="Remove", command=lambda: self._remove(variables))
        remove.grid(row=row, column=len(self._choices), padx=4)
        widgets.append(remove)
        self.rows.append((variables, widgets))
        self._add.grid(row=row + 1, column=0, sticky="w")
        self._changed()

    def _remove(self, variables):
        for row in self.rows:
            if row[0] is variables:
                for widget in row[1]:
                    widget.destroy()
                self.rows.remove(row)
                break
        for index, (_, widgets) in enumerate(self.rows, start=1):
            for widget in widgets:
                widget.grid_configure(row=index)
        self._add.grid(row=len(self.rows) + 1, column=0)
        self._changed()

    def fill(self, values):
        for _, widgets in self.rows:
            for widget in widgets:
                widget.destroy()
        self.rows.clear()
        self._add.grid(row=1, column=0)
        for value in values:
            self.add(value)

    def values(self):
        return tuple(tuple(var.get() for var in variables) for variables, _ in self.rows)


class RuleAuthoringDialog(tk.Toplevel):
    """Separate save, confirm, dry-run and activate gates; closing never reloads."""

    def __init__(
        self, parent: tk.Misc, session: Session, case_id: int, run_id: str,
        service: RuleAuthoring,
    ) -> None:
        super().__init__(parent)
        self._session, self._case_id, self._run_id = session, case_id, run_id
        self._service = service
        self._doc_types = []
        self._draft: ClickRuleDraft | None = None
        self._dirty = self._confirmed = self._tested = self._rendering = False
        self._image = None
        self._page = None
        self._start = None
        self.title("Create a rule from this PDF")
        self.geometry("1180x820")
        self.minsize(860, 620)
        self._build()
        self._update_actions()
        self._load_doc_types()

    def _build(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        top = ttk.Frame(self, padding=8)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Document type").pack(side="left")
        self._type = ttk.Combobox(top, state="readonly", width=24)
        self._type.pack(side="left", padx=4)
        ttk.Label(top, text="Rule ID").pack(side="left")
        self._rule_id = ttk.Entry(top, width=20)
        self._rule_id.pack(side="left", padx=4)
        self._begin_button = ttk.Button(top, text="Begin draft", command=self._begin)
        self._begin_button.pack(side="left")

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.grid(row=1, column=0, sticky="nsew", padx=8)
        pdf = ttk.Frame(panes)
        pdf.columnconfigure(0, weight=1)
        pdf.rowconfigure(2, weight=1)
        panes.add(pdf, weight=1)
        page_controls = ttk.Frame(pdf)
        page_controls.grid(row=0, column=0, sticky="ew")
        ttk.Label(page_controls, text="Page").pack(side="left")
        self._page_number = ttk.Spinbox(page_controls, from_=1, to=1, width=5)
        self._page_number.set("1")
        self._page_number.pack(side="left", padx=4)
        self._page_button = ttk.Button(page_controls, text="Show page", command=self._load_page)
        self._page_button.pack(side="left")
        self._page_info = ttk.Label(page_controls)
        self._page_info.pack(side="left", padx=4)
        selection = ttk.Frame(pdf)
        selection.grid(row=1, column=0, sticky="ew", pady=6)
        self._target = ttk.Combobox(
            selection, values=tuple(t.value for t in ClickTarget), state="readonly", width=10,
        )
        self._target.set(ClickTarget.REQUIRED.value)
        self._target.pack(side="left")
        self._target.bind("<<ComboboxSelected>>", lambda e: self._target_changed())
        self._name_label = ttk.Label(selection, text="Anchor class")
        self._name_label.pack(side="left", padx=4)
        self._name = ttk.Combobox(selection, state="readonly", width=20)
        self._name.pack(side="left")
        self._canvas = tk.Canvas(pdf, background="#dddddd", highlightthickness=0)
        self._canvas.grid(row=2, column=0, sticky="nsew")
        ybar = ttk.Scrollbar(pdf, orient="vertical", command=self._canvas.yview)
        ybar.grid(row=2, column=1, sticky="ns")
        xbar = ttk.Scrollbar(pdf, orient="horizontal", command=self._canvas.xview)
        xbar.grid(row=3, column=0, sticky="ew")
        self._canvas.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self._canvas.bind("<ButtonPress-1>", self._press)
        self._canvas.bind("<B1-Motion>", self._drag)
        self._canvas.bind("<ButtonRelease-1>", self._select)
        ttk.Label(pdf, text="Click a word or drag a rectangle. Save manual edits before selecting.",
                  wraplength=420).grid(row=4, column=0, sticky="w", pady=4)

        editor = ttk.Frame(panes)
        editor.columnconfigure(0, weight=1)
        editor.rowconfigure(1, weight=1)
        panes.add(editor, weight=1)
        ttk.Label(editor, text="Edit terms, fixed fields and extractor patterns below.",
                  wraplength=440).grid(row=0, column=0, sticky="w", pady=4)
        self._notebook = ttk.Notebook(editor)
        self._notebook.grid(row=1, column=0, sticky="nsew")
        self._editors = {}
        for key, title in (("required", "Required terms"), ("forbidden", "Forbidden terms"),
                           ("fields", "Fixed fields"), ("extractors", "Extractors")):
            frame = ttk.Frame(self._notebook)
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(0, weight=1)
            self._notebook.add(frame, text=title)
            self._editors[key] = frame
        self._self_tests = Table(
            self._notebook,
            (("field", "Field", 100), ("expected", "Expected", 140),
             ("actual", "Actual", 140), ("passed", "Result", 70)),
            height=5, stretch=("expected", "actual"), horizontal_scroll=True,
        )
        self._notebook.add(self._self_tests, text="Selection tests")
        report_frame = ttk.Frame(self._notebook)
        report_frame.columnconfigure(0, weight=1)
        report_frame.rowconfigure(1, weight=1)
        self._notebook.add(report_frame, text="Dry-run report")
        self._report_summary = ttk.Label(report_frame, text="No dry-run yet.", wraplength=480)
        self._report_summary.grid(row=0, column=0, sticky="w", pady=6)
        self._report = Table(
            report_frame,
            (("file", "Matching file", 120), ("conflicts", "Conflicting rules", 150),
             ("extractors", "Extractor success", 170), ("risk", "False-positive risk", 140)),
            height=5, stretch=("extractors",), horizontal_scroll=True,
        )
        self._report.grid(row=1, column=0, sticky="nsew")
        bottom = ttk.Frame(self, padding=8)
        bottom.grid(row=2, column=0, sticky="ew")
        ttk.Label(bottom, text="Human author").pack(side="left")
        self._actor = ttk.Entry(bottom, width=18)
        self._actor.insert(0, self._session.user.username)
        self._actor.pack(side="left", padx=4)
        self._actions = {}
        for key, label, command in (
            ("edit", "Save edits", self._save), ("confirm", "Confirm draft", self._confirm),
            ("dry_run", "Dry-run", self._dry_run), ("activate", "Activate", self._activate),
        ):
            button = ttk.Button(bottom, text=label, command=command)
            button.pack(side="left", padx=3)
            self._actions[key] = button
        ttk.Button(bottom, text="Close", command=self.destroy).pack(side="right")
        self._status = tk.StringVar(value="Choose a document type and a new rule ID.")
        ttk.Label(self, textvariable=self._status, wraplength=1100).grid(
            row=3, column=0, sticky="ew", padx=8, pady=(0, 8),
        )

    def _fail(self, exc):
        self._status.set(describe_error(exc))

    def _load_doc_types(self):
        try:
            choices = self._service.doc_types(self._session)
        except AppError as exc:
            self._fail(exc)
            self._begin_button.configure(state="disabled")
            return
        self._doc_types = choices
        self._type.configure(values=tuple(d.name for d in choices))
        if choices:
            self._type.current(0)
        else:
            self._begin_button.configure(state="disabled")
            self._status.set("No document types are available in the registry.")

    def _begin(self):
        if self._draft is not None:
            return
        try:
            draft = self._service.begin(
                self._session, self._case_id, self._run_id, self._rule_id.get().strip(), self._type.get(),
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._render(draft)
        self._begin_button.configure(state="disabled")
        self._type.configure(state="disabled")
        self._rule_id.configure(state="disabled")
        self._status.set("Draft opened. Choose Show page, then click text or drag a rectangle.")

    def _load_page(self):
        if self._draft is None:
            return
        try:
            try:
                number = int(self._page_number.get())
            except ValueError:
                raise RuleAuthoringError("page_number") from None
            page = self._service.page(self._session, self._draft.draft_id, number)
            image = tk.PhotoImage(master=self, data=base64.b64encode(page.png), format="png")
        except (AppError, tk.TclError) as exc:
            self._fail(exc)
            return
        self._page, self._image = page, image
        self._start = None
        self._canvas.delete("all")
        self._canvas.create_image(0, 0, image=image, anchor="nw")
        self._canvas.configure(scrollregion=(0, 0, page.width, page.height))
        self._canvas.xview_moveto(0)
        self._canvas.yview_moveto(0)
        self._page_number.set(str(page.page))
        self._page_number.configure(to=page.page_count)
        self._page_info.configure(text=f"of {page.page_count}")
        self._status.set("Choose a target, then click a word or drag a rectangle on the PDF.")

    def _target_changed(self):
        if self._draft is None:
            return
        target = self._target.get()
        doc_type = self._draft.doc_type
        choices = ()
        if target == ClickTarget.REQUIRED.value:
            choices = doc_type.minimum_anchor_classes
            self._name_label.configure(text="Anchor class")
        elif target == ClickTarget.FIELD.value:
            choices = tuple(f.name for f in doc_type.fields)
            self._name_label.configure(text="Registry field")
        else:
            self._name_label.configure(text="No name needed")
        self._name.configure(values=choices, state="readonly" if choices else "disabled")
        self._name.set(choices[0] if choices else "")

    def _press(self, event):
        self._start = None
        if self._page is None or self._dirty:
            if self._dirty:
                self._status.set("Save edits before selecting more PDF text.")
            return
        self._start = (self._canvas.canvasx(event.x), self._canvas.canvasy(event.y))
        self._canvas.delete("selection")

    def _drag(self, event):
        if self._start is not None:
            self._canvas.delete("selection")
            self._canvas.create_rectangle(
                *self._start, self._canvas.canvasx(event.x), self._canvas.canvasy(event.y),
                outline="blue", tags="selection",
            )

    def _select(self, event):
        if self._start is None or self._draft is None or self._page is None or self._dirty:
            return
        x0, y0 = self._start
        self._start = None
        x1, y1 = self._canvas.canvasx(event.x), self._canvas.canvasy(event.y)
        box = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        try:
            draft = self._service.select(
                self._session, self._draft.draft_id, self._page.page, box,
                ClickTarget(self._target.get()), self._name.get(),
            )
        except AppError as exc:
            self._fail(exc)
            return
        self._render(draft)
        if draft.self_tests:
            self._notebook.select(self._self_tests)
        self._status.set("Selection added to the draft. Review the entries and selection tests.")

    def _changed(self):
        if self._rendering:
            return
        self._dirty = True
        self._confirmed = self._tested = False
        self._clear_report()
        self._status.set("Unsaved edits. Save edits before confirming, testing, activating or selecting PDF text.")
        self._update_actions()

    def _save(self):
        if self._draft is None or not self._dirty:
            return
        try:
            definition = replace(
                self._draft.definition,
                required=tuple(RuleTerm(text, anchor, MatchMode(mode))
                               for text, anchor, mode in self._required.values()),
                forbidden=tuple(RuleTerm(text, match_mode=MatchMode(mode))
                                for text, mode in self._forbidden.values()),
                fields=self._fields.values(),
                extractors=self._extractors.values(),
            )
            draft = self._service.edit(self._session, self._draft.draft_id, definition)
        except AppError as exc:
            self._fail(exc)
            return
        self._render(draft)
        self._status.set("Edits saved and selection tests refreshed. Confirm draft is a separate step.")

    def _confirm(self):
        if self._draft is None or self._dirty:
            return
        self._confirmed = self._tested = False
        self._update_actions()
        try:
            rule = self._service.confirm(self._session, self._draft.draft_id, self._actor.get().strip())
        except AppError as exc:
            self._fail(exc)
            return
        self._confirmed = True
        self._clear_report()
        self._update_actions()
        self._status.set(f"Rule {rule.rule_id} v{rule.version}: {rule.status.value}. Run Dry-run before Activate.")

    def _dry_run(self):
        if self._draft is None or self._dirty or not self._confirmed:
            return
        self._tested = False
        self._clear_report()
        self._update_actions()
        try:
            report = self._service.dry_run(self._session, self._draft.draft_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._tested = True
        self._report_summary.configure(
            text=f"{report.rule_id} v{report.version}: {report.files_checked} files checked; "
                 f"{len(report.matches)} matches; {report.new_conflicts} new conflicts. "
                 f"Extractor success rate: {report.extractor_success_rate if report.extractor_success_rate is not None else 'not applicable'}.",
        )
        self._report.fill(report.matches, lambda m: (
            m.file_id, ", ".join(m.already_matched_by) or "None",
            ", ".join(f"{field}: {'PASS' if ok else 'FAIL'}" for field, ok in m.extractor_success),
            "YES" if m.false_positive_risk else "No",
        ))
        self._notebook.select(self._report.master)
        self._update_actions()
        self._status.set("Dry-run complete. Review matches, conflicts, extractor results and risks before Activate.")

    def _activate(self):
        if self._draft is None or self._dirty or not self._confirmed or not self._tested:
            return
        try:
            rule = self._service.activate(self._session, self._draft.draft_id, self._actor.get().strip())
        except AppError as exc:
            self._fail(exc)
            return
        self._confirmed = self._tested = False
        self._update_actions()
        self._status.set(
            f"Rule {rule.rule_id} v{rule.version}: {rule.status.value}. "
            "The classifier is still paused. Close this editor, then choose Reload in the pause window.",
        )

    def _clear_report(self):
        self._report.fill((), lambda row: row)
        self._report_summary.configure(text="No current dry-run. Save and confirm any changes before testing.")

    def _update_actions(self):
        ready = self._draft is not None
        self._page_button.configure(state="normal" if ready else "disabled")
        states = {
            "edit": ready and self._dirty,
            "confirm": ready and not self._dirty,
            "dry_run": ready and not self._dirty and self._confirmed,
            "activate": ready and not self._dirty and self._confirmed and self._tested,
        }
        for key, enabled in states.items():
            self._actions[key].configure(state="normal" if enabled else "disabled")

    def _render(self, draft):
        self._rendering = True
        self._draft = draft
        anchors = draft.doc_type.minimum_anchor_classes
        fields = tuple(f.name for f in draft.doc_type.fields)
        modes = tuple(m.value for m in MatchMode)
        if not hasattr(self, "_required"):
            self._required = _Rows(self._editors["required"], ("Term", "Anchor class", "Match mode"),
                                   (None, anchors, modes), self._changed)
            self._forbidden = _Rows(self._editors["forbidden"], ("Term", "Match mode"),
                                    (None, modes), self._changed)
            self._fields = _Rows(self._editors["fields"], ("Registry field", "Fixed value"),
                                 (fields, None), self._changed)
            self._extractors = _Rows(self._editors["extractors"], ("Registry field", "Extractor regex"),
                                     (fields, None), self._changed)
            for rows in (self._required, self._forbidden, self._fields, self._extractors):
                rows.grid(row=0, column=0, sticky="nsew")
        definition = draft.definition
        self._required.fill(tuple((t.text, t.anchor_class, t.match_mode.value) for t in definition.required))
        self._forbidden.fill(tuple((t.text, t.match_mode.value) for t in definition.forbidden))
        self._fields.fill(definition.fields)
        self._extractors.fill(definition.extractors)
        self._self_tests.fill(draft.self_tests, lambda t: (
            t.field, t.expected, t.actual if t.actual is not None else "(no match)", "PASS" if t.passed else "FAIL",
        ))
        self._dirty = self._confirmed = self._tested = False
        self._rendering = False
        self._target_changed()
        self._clear_report()
        self._update_actions()

    def show(self):
        self.transient(self.master)
        self.grab_set()
        self.wait_window(self)
