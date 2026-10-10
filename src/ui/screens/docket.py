"""Docket tab: saved eCourts searches, runs, detected changes and docket PDFs."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from contracts import (
    DOCKET_PHASE_CASE,
    DOCKET_PHASE_DOWNLOAD,
    DOCKET_PHASE_SEARCH,
    AppError,
    CaseRecord,
    ChangeRecord,
    DocketSearcher,
    PartyRole,
    SavedSearch,
    SearchMode,
    SearchParams,
    SearchRun,
)

from src.ui.screens.base import Field, Screen, Shell, Table, fmt_date, fmt_dt, parse_date

_PHASES = {DOCKET_PHASE_SEARCH: "Searching the portal", DOCKET_PHASE_CASE: "Fetching case", DOCKET_PHASE_DOWNLOAD: "Saving docket"}
_MODES: dict[str, SearchMode] = {
    "Attorney bar number": SearchMode.ATTORNEY,
    "Case number": SearchMode.CASE_NUMBER,
    "Party name": SearchMode.PARTY,
    "Filing date range": SearchMode.DATE_RANGE,
}
_ROLES: dict[str, PartyRole] = {
    "(none)": PartyRole.NONE,
    "Opposing counsel": PartyRole.OPPOSING_COUNSEL,
    "Opposing party": PartyRole.OPPOSING_PARTY,
    "Witness": PartyRole.WITNESS,
}


class DocketScreen(Screen):
    title = "Docket"

    def __init__(self, parent: tk.Misc, shell: Shell, docket: DocketSearcher) -> None:
        self._docket = docket
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)
        self.rowconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        searches = ttk.LabelFrame(self, text="Saved searches", padding=8)
        searches.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        searches.columnconfigure(0, weight=1)
        searches.rowconfigure(0, weight=1)
        self._searches = Table(
            searches,
            (
                ("id", "Id", 40),
                ("label", "Label", 150),
                ("mode", "Mode", 90),
                ("criteria", "Criteria", 180),
                ("party", "Tracked party", 130),
                ("role", "Role", 50),
                ("last_run", "Last run", 140),
            ),
            height=6,
            stretch=("criteria",),
        )
        self._searches.grid(row=0, column=0, sticky="nsew")
        self._searches.on_select(self._on_search_selected)
        row = ttk.Frame(searches)
        row.grid(row=1, column=0, sticky="e", pady=(8, 0))
        ttk.Button(row, text="Refresh", command=self.refresh).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Delete", command=self._on_delete).pack(side="left")

        form = ttk.LabelFrame(self, text="New search", padding=8)
        form.grid(row=0, column=1, rowspan=2, sticky="nsew")
        form.columnconfigure(1, weight=1)
        self._label = Field(form, 0, "Label", width=28)
        ttk.Label(form, text="Mode").grid(row=1, column=0, sticky="w", pady=2, padx=(0, 8))
        self._mode = ttk.Combobox(form, state="readonly", width=26, values=list(_MODES))
        self._mode.current(0)
        self._mode.grid(row=1, column=1, sticky="w", pady=2)
        self._bar_number = Field(form, 2, "Bar number", width=28)
        self._case_number = Field(form, 3, "Case number", width=28)
        self._first_name = Field(form, 4, "First name", width=28)
        self._last_name = Field(form, 5, "Last name", width=28)
        self._start_date = Field(form, 6, "Start date (YYYY-MM-DD)", width=28)
        self._end_date = Field(form, 7, "End date (YYYY-MM-DD)", width=28)
        self._case_status = Field(form, 8, "Case status (optional)", width=28)
        self._tracked_party = Field(form, 9, "Tracked party", width=28)
        ttk.Label(form, text="Party role").grid(row=10, column=0, sticky="w", pady=2, padx=(0, 8))
        self._role = ttk.Combobox(form, state="readonly", width=26, values=list(_ROLES))
        self._role.current(0)
        self._role.grid(row=10, column=1, sticky="w", pady=2)
        ttk.Button(form, text="Save search", command=self._on_save).grid(row=11, column=0, columnspan=2, sticky="e", pady=(8, 0))

        actions = ttk.Frame(self)
        actions.grid(row=1, column=0, sticky="ew", pady=8, padx=(0, 8))
        actions.columnconfigure(2, weight=1)
        ttk.Button(actions, text="Run selected search", command=self._on_run).grid(row=0, column=0, padx=(0, 16))
        ttk.Label(actions, text="Docket PDFs folder").grid(row=0, column=1)
        self._dest = ttk.Entry(actions)
        self._dest.grid(row=0, column=2, sticky="ew", padx=4)
        ttk.Button(actions, text="Browse...", command=self._on_browse).grid(row=0, column=3, padx=(0, 8))
        ttk.Button(actions, text="Save docket PDFs", command=self._on_print).grid(row=0, column=4)

        results = ttk.Notebook(self)
        results.grid(row=2, column=0, sticky="nsew", padx=(0, 8))
        runs = ttk.Frame(results, padding=4)
        runs.columnconfigure(0, weight=1)
        runs.rowconfigure(0, weight=1)
        self._runs = Table(
            runs,
            (
                ("id", "Run", 50),
                ("started", "Started", 140),
                ("status", "Status", 80),
                ("cases", "Cases", 60),
                ("changes", "Changes", 60),
                ("error", "Error", 200),
            ),
            height=6,
            stretch=("error",),
        )
        self._runs.grid(row=0, column=0, sticky="nsew")
        self._runs.on_select(self._on_run_selected)
        results.add(runs, text="Runs")

        changes = ttk.Frame(results, padding=4)
        changes.columnconfigure(0, weight=1)
        changes.rowconfigure(0, weight=1)
        self._changes = Table(
            changes,
            (
                ("case", "Case", 130),
                ("type", "Change", 90),
                ("old", "Before", 180),
                ("new", "After", 220),
                ("detected", "Detected", 140),
            ),
            height=6,
            stretch=("new",),
        )
        self._changes.grid(row=0, column=0, sticky="nsew")
        results.add(changes, text="Changes of selected run")

        cases = ttk.Frame(results, padding=4)
        cases.columnconfigure(0, weight=1)
        cases.rowconfigure(0, weight=1)
        self._cases = Table(
            cases,
            (
                ("number", "Case", 130),
                ("style", "Style", 200),
                ("type", "Type", 60),
                ("status", "Status", 80),
                ("filed", "Filed", 90),
                ("judge", "Judge", 120),
                ("events", "Events", 60),
                ("seen", "Last seen", 140),
            ),
            height=6,
            stretch=("style",),
        )
        self._cases.grid(row=0, column=0, sticky="nsew")
        results.add(cases, text="Cases last seen")

    def refresh(self) -> None:
        self._searches.fill((), lambda r: r)
        self._clear_results()
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._docket.searches(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._searches.fill(rows, self._format_search)

    # --- handlers: one interface call each --------------------------------- #

    def _on_search_selected(self) -> None:
        self._refresh_runs()
        self._refresh_cases()

    def _on_run_selected(self) -> None:
        self._refresh_changes()

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose where to save docket PDFs")
        if chosen:
            self._dest.delete(0, "end")
            self._dest.insert(0, chosen)

    def _on_save(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        label = self._label.get()
        if not label:
            self._status("Enter a label for the search.")
            return
        try:
            params = SearchParams(
                mode=_MODES[self._mode.get()],
                bar_number=self._bar_number.get(),
                case_number=self._case_number.get(),
                first_name=self._first_name.get(),
                last_name=self._last_name.get(),
                start_date=parse_date(self._start_date.get()),
                end_date=parse_date(self._end_date.get()),
                status=self._case_status.get(),
            )
        except ValueError:
            self._status("Dates must be written YYYY-MM-DD.")
            return
        try:
            saved = self._docket.save_search(session, case_id, label, params, self._tracked_party.get(), _ROLES[self._role.get()])
        except AppError as exc:
            self._fail(exc)
            return
        self._status(f"Saved search {saved.id}: {saved.label}.")
        self.refresh()
        self._searches.select_where(lambda s: s.id == saved.id)

    def _on_delete(self) -> None:
        context = self._context()
        search = self._searches.first_selected()
        if context is None:
            return
        if search is None:
            self._status("Select a saved search first.")
            return
        if not self._confirm(f"Delete search '{search.label}' and every run, case and change it recorded?"):
            return
        session, case_id = context
        try:
            self._docket.delete_search(session, case_id, search.id)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(f"Deleted search {search.id}.")
        self.refresh()

    def _on_run(self) -> None:
        context = self._context()
        search = self._searches.first_selected()
        if context is None:
            return
        if search is None:
            self._status("Select a saved search first.")
            return
        session, case_id = context
        try:
            run = self._docket.run(session, case_id, search.id, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha)
        except AppError as exc:
            self._fail(exc)
            self._on_search_selected()
            return
        self._status(f"Run {run.id} {run.status.value}: {run.cases_seen} case(s) seen, {run.changes_found} change(s).")
        self.refresh()
        self._searches.select_where(lambda s: s.id == search.id)
        self._on_search_selected()
        self._runs.select_where(lambda r: r.id == run.id)
        self._refresh_changes()

    def _on_print(self) -> None:
        context = self._context()
        search = self._searches.first_selected()
        if context is None:
            return
        if search is None:
            self._status("Select a saved search first.")
            return
        dest = self._dest.get().strip()
        if not dest:
            self._status("Choose the folder to save docket PDFs into.")
            return
        session, case_id = context
        try:
            result = self._docket.print_dockets(session, case_id, search.id, dest, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(f"Docket PDFs: {result.saved} saved, {result.failed} failed, under {result.dest_folder}.")

    def _refresh_runs(self) -> None:
        self._runs.fill((), lambda r: r)
        self._changes.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        search = self._searches.first_selected()
        if session is None or case_id is None or search is None:
            return
        try:
            rows = self._docket.runs(session, case_id, search.id)
        except AppError as exc:
            self._fail(exc)
            return
        self._runs.fill(rows, self._format_run)

    def _refresh_cases(self) -> None:
        self._cases.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        search = self._searches.first_selected()
        if session is None or case_id is None or search is None:
            return
        try:
            rows = self._docket.cases(session, case_id, search.id)
        except AppError as exc:
            self._fail(exc)
            return
        self._cases.fill(rows, self._format_case)

    def _refresh_changes(self) -> None:
        self._changes.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        run = self._runs.first_selected()
        if session is None or case_id is None or run is None:
            return
        try:
            rows = self._docket.changes(session, case_id, run.id)
        except AppError as exc:
            self._fail(exc)
            return
        self._changes.fill(rows, self._format_change)

    # --- human gates (patched in tests) ------------------------------------- #

    def _on_captcha(self) -> None:
        """Blocks until the human says the CAPTCHA in the browser is solved."""
        messagebox.showinfo(
            "CAPTCHA required",
            "The portal is showing a CAPTCHA. Solve it in the browser window, then click OK to continue.",
            parent=self.root,
        )

    def _confirm(self, question: str) -> bool:
        return bool(messagebox.askyesno("Confirm", question, parent=self.root))

    # --- rendering ---------------------------------------------------------- #

    def _clear_results(self) -> None:
        for table in (self._runs, self._changes, self._cases):
            table.fill((), lambda r: r)

    @staticmethod
    def _criteria(p: SearchParams) -> str:
        if p.mode is SearchMode.ATTORNEY:
            text = f"bar {p.bar_number}"
        elif p.mode is SearchMode.CASE_NUMBER:
            text = p.case_number
        elif p.mode is SearchMode.PARTY:
            text = f"{p.last_name}, {p.first_name}".rstrip(", ")
        else:
            text = f"{fmt_date(p.start_date)} to {fmt_date(p.end_date)}"
        return f"{text} [{p.status}]" if p.status else text

    def _format_search(self, s: SavedSearch) -> tuple[str, ...]:
        return (str(s.id), s.label, s.params.mode.value, self._criteria(s.params), s.tracked_party, s.tracked_party_role.value, fmt_dt(s.last_run_at))

    @staticmethod
    def _format_run(r: SearchRun) -> tuple[str, ...]:
        return (str(r.id), fmt_dt(r.started_at), r.status.value, str(r.cases_seen), str(r.changes_found), r.error)

    @staticmethod
    def _format_change(c: ChangeRecord) -> tuple[str, ...]:
        return (c.case_number, c.change_type.value, c.old_value, c.new_value, fmt_dt(c.detected_at))

    @staticmethod
    def _format_case(c: CaseRecord) -> tuple[str, ...]:
        return (c.case_number, c.style, c.case_type, c.status, fmt_date(c.filed_date), c.judge, str(len(c.events)), fmt_dt(c.last_seen_at))
