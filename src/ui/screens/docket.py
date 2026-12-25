"""Docket tab: saved eCourts searches, runs, detected changes and docket PDFs."""

from __future__ import annotations

import tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk

from contracts import (
    DOCKET_PHASE_CASE,
    DOCKET_PHASE_DOWNLOAD,
    DOCKET_PHASE_DOCUMENT,
    DOCKET_PHASE_SEARCH,
    AppError,
    CaseRecord,
    ChangeRecord,
    DocketSearcher,
    DocketWorker, DocketWorkerEventKind, DocketPrintResult,
    IncompleteCollectionError,
    PartyRole,
    SavedSearch,
    SearchMode,
    SearchParams,
    SearchRun,
    Session,
)

from src.ui.screens.base import Field, Screen, Shell, Table, bring_to_front, fmt_date, fmt_dt, parse_date
from src.ui.errors import describe_error

_PHASES = {DOCKET_PHASE_SEARCH: "Searching the portal", DOCKET_PHASE_CASE: "Fetching case", DOCKET_PHASE_DOWNLOAD: "Saving docket", DOCKET_PHASE_DOCUMENT: "Saving filing"}
_MODES: dict[str, SearchMode] = {
    "Attorney bar number": SearchMode.ATTORNEY,
    "Case number": SearchMode.CASE_NUMBER,
    "Party name": SearchMode.PARTY,
    "Filing date range": SearchMode.DATE_RANGE,
}
_ROLES: dict[str, PartyRole] = {
    "(none)": PartyRole.NONE,
    "Plaintiff": PartyRole.PLAINTIFF,
    "Defendant": PartyRole.DEFENDANT,
    "Attorney": PartyRole.ATTORNEY,
    "Opposing counsel": PartyRole.OPPOSING_COUNSEL,
    "Opposing party": PartyRole.OPPOSING_PARTY,
    "Witness": PartyRole.WITNESS,
}


def _parse_search_date(text: str) -> date | None:
    try:
        return parse_date(text)
    except ValueError:
        return datetime.strptime(text, "%m/%d/%Y").date()


class DocketScreen(Screen):
    title = "Docket"

    def __init__(self, parent: tk.Misc, shell: Shell, docket: DocketSearcher, worker: DocketWorker | None = None) -> None:
        self._docket = docket
        self._worker = worker
        self._job = None
        self._job_context = None
        self._editing: SavedSearch | None = None
        super().__init__(parent, shell)

    @property
    def busy(self) -> bool:
        return self._job is not None

    def _portal_busy(self) -> bool:
        if self.busy:
            return True
        if getattr(self._shell, "schedule_busy", lambda: False)():
            self._status("Wait for scheduled docket work to finish.")
            return True
        return False

    def _context(self) -> tuple[Session, int] | None:
        if self._shell.session is None:
            self._status("Log in first.")
            return None
        if self._shell.case_id is None:
            self._status("Create or select a workspace above, such as Bannon. No case number is needed for an attorney search.")
            return None
        return self._shell.session, self._shell.case_id

    def cancel(self) -> None:
        if self.busy and self._worker:
            self._worker.cancel(self._job)
            self._status("Cancelling; completed downloads will be kept.")

    def _start_job(self, session, case_id, search, dest=None) -> None:
        if self.busy:
            return
        try:
            self._job = (self._worker.start_run(session, case_id, search.id) if dest is None else
                         self._worker.start_print(session, case_id, search.id, dest))
        except AppError as exc:
            self._fail(exc)
            return
        self._job_context = (session, case_id, search.id)
        for button in (self._run_search, self._download_dockets, self._open_browser, self._delete_search, self._edit_search):
            button.state(["disabled"])
        self._cancel_job.state(["!disabled"])
        self._status("Docket work running in the background...")
        self.after(50, self._poll_job)

    def _poll_job(self) -> None:
        for event in self._worker.events():
            if event.job_id != self._job:
                continue
            if event.kind is DocketWorkerEventKind.PROGRESS and event.progress:
                self._progress(_PHASES)(event.progress)
            elif event.kind is DocketWorkerEventKind.CAPTCHA:
                if not getattr(self._shell, "_closing", False):
                    self._on_captcha()
                    self._worker.answer_captcha(event.job_id, event.prompt_id)
            elif event.kind is DocketWorkerEventKind.FINISHED:
                context = self._job_context
                self._job = None
                for button in (self._run_search, self._download_dockets, self._open_browser, self._delete_search, self._edit_search):
                    button.state(["!disabled"])
                self._cancel_job.state(["disabled"])
                result = event.result or getattr(event.error, "print_result", None)
                if event.error:
                    self._fail(event.error)
                    if isinstance(result, DocketPrintResult) and not isinstance(event.error, IncompleteCollectionError):
                        self._status(f"{describe_error(event.error)} {self._print_summary(result)}")
                elif isinstance(result, DocketPrintResult):
                    self._status(self._print_summary(result))
                elif isinstance(result, SearchRun):
                    self._status(f"Run {result.id} {result.status.value}: {result.cases_seen} case(s) seen, {result.changes_found} change(s).")
                if context and (self._shell.session, self._shell.case_id) == context[:2]:
                    self.refresh()
                    self._searches.select_where(lambda s: s.id == context[2])
                    self._on_search_selected()
                    run = result if isinstance(result, SearchRun) else getattr(event.error, "run", None)
                    if run:
                        self._runs.select_where(lambda r: r.id == run.id)
                        self._refresh_changes()
                        self._pages.select(self._runs_page)
        if self.busy:
            self.after(50, self._poll_job)

    @staticmethod
    def _print_summary(result: DocketPrintResult) -> str:
        f = result.filings
        prefix = "Complete" if f.complete and not result.failed else "Partial / incomplete"
        why = "".join(f" [{x.case_number}: {x.reason}]" for x in result.failures)
        return (f"{prefix}. {result.cases_found} cases found. Docket PDFs: {result.saved} saved, {result.already_present} already present, {result.failed} failed{why}. "
                f"Filings: {f.discovered} discovered, {f.saved} saved, {f.already_present} already present, "
                f"{f.unavailable} unavailable, {f.failed} failed; {len(f.issues)} discovery issue(s). Under {result.dest_folder}.")

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        browser = ttk.Frame(self)
        browser.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._open_browser = ttk.Button(browser, text="Open debug Chrome", command=self._on_open_browser)
        self._open_browser.pack(side="left", padx=(0, 12))
        state = ttk.Frame(browser)
        state.pack(side="right", padx=(12, 0))
        ttk.Label(state, text="State").pack(side="left", padx=(0, 4))
        self._state = ttk.Combobox(state, state="readonly", width=16, values=("North Carolina",))
        self._state.current(0)
        self._state.pack(side="left")
        ttk.Label(state, text="More states planned.").pack(side="left", padx=(6, 0))
        ttk.Label(browser, text="Create/select a workspace above; attorney searches use a bar number.\nSave a search, run it, then download dockets and case files.").pack(side="left")

        self._pages = ttk.Notebook(self)
        self._pages.grid(row=1, column=0, sticky="nsew")
        new_search = ttk.Frame(self._pages, padding=8)
        new_search.columnconfigure(0, weight=1)
        new_search.rowconfigure(0, weight=1)
        self._pages.add(new_search, text="New search")
        self._new_search_page = new_search

        # The form scrolls independently; Save and the workflow actions stay
        # visible even at the window's minimum size or with larger fonts.
        canvas = tk.Canvas(new_search, highlightthickness=0, width=1, height=1)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(new_search, orient="vertical", command=canvas.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        canvas.configure(yscrollcommand=scroll.set)
        form = ttk.Frame(canvas, padding=(0, 0, 8, 0))
        form.columnconfigure((0, 1), weight=1)
        criteria = ttk.Frame(form, padding=(0, 0, 16, 0))
        criteria.grid(row=0, column=0, sticky="new")
        criteria.columnconfigure(1, weight=1)
        options = ttk.Frame(form)
        options.grid(row=0, column=1, sticky="new")
        options.columnconfigure(1, weight=1)
        form_window = canvas.create_window((0, 0), window=form, anchor="nw")
        form.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(form_window, width=e.width))
        # Tab navigation must reveal entries below the current viewport too.
        self._form_canvas = canvas
        self._label = Field(criteria, 0, "Label", width=18)
        ttk.Label(criteria, text="Mode").grid(row=1, column=0, sticky="w", pady=2, padx=(0, 8))
        self._mode = ttk.Combobox(criteria, state="readonly", width=18, values=list(_MODES))
        self._mode.current(0)
        self._mode.grid(row=1, column=1, sticky="ew", pady=2)
        self._bar_number = Field(criteria, 2, "Bar number", width=18)
        self._case_number = Field(criteria, 3, "Case number", width=18)
        self._first_name = Field(criteria, 4, "First name", width=18)
        self._last_name = Field(criteria, 5, "Last name", width=18)
        self._dob_from = Field(criteria, 6, "Birth date from (optional)", width=18)
        self._dob_to = Field(criteria, 7, "Birth date to (optional)", width=18)
        self._start_date = Field(options, 0, "Filed from (optional)", width=18)
        self._end_date = Field(options, 1, "Filed to (optional)", width=18)
        self._case_status = Field(options, 2, "Case status (optional)", width=18)
        self._tracked_party = Field(options, 3, "Tracked party", width=18)
        ttk.Label(options, text="Party role (optional)").grid(row=4, column=0, sticky="w", pady=2, padx=(0, 8))
        self._role = ttk.Combobox(options, state="readonly", width=18, values=list(_ROLES))
        self._role.current(0)
        self._role.grid(row=4, column=1, sticky="ew", pady=2)
        ttk.Label(options, text="Dates: YYYY-MM-DD or MM/DD/YYYY.\nLeave blank to skip a date filter.").grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        for group in (criteria, options):
            for child in group.winfo_children():
                child.bind("<FocusIn>", lambda e: self._reveal_field(canvas, form, e.widget))
                # Keep combobox wheel events from changing the current mode/role.
                child.bind("<MouseWheel>", lambda e: self._scroll_form(canvas, e))
        canvas.bind("<MouseWheel>", lambda e: self._scroll_form(canvas, e))
        buttons = ttk.Frame(new_search)
        buttons.grid(row=1, column=0, columnspan=2, sticky="e", pady=(8, 0))
        self._cancel_edit = ttk.Button(buttons, text="Cancel edit", command=self._end_edit)
        self._save_search = ttk.Button(buttons, text="Save search", command=self._on_save)
        self._save_search.pack(side="right")

        searches = ttk.Frame(self._pages, padding=8)
        self._pages.add(searches, text="Saved searches")
        self._saved_page = searches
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
                ("role", "Role", 100),
                ("last_run", "Last run", 140),
            ),
            height=6,
            stretch=("criteria",),
            horizontal_scroll=True,
        )
        self._searches.grid(row=0, column=0, sticky="nsew")
        self._searches.on_select(self._on_search_selected)
        row = ttk.Frame(searches)
        row.grid(row=1, column=0, sticky="e", pady=(8, 0))
        ttk.Button(row, text="Refresh", command=self.refresh).pack(side="left", padx=(0, 8))
        self._edit_search = ttk.Button(row, text="Edit", command=self._on_edit)
        self._edit_search.pack(side="left", padx=(0, 8))
        self._delete_search = ttk.Button(row, text="Delete", command=self._on_delete)
        self._delete_search.pack(side="left")

        actions = ttk.Frame(self)
        actions.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        actions.columnconfigure(1, weight=1)
        self._run_search = ttk.Button(actions, text="Run selected search", command=self._on_run)
        self._run_search.grid(row=0, column=0, sticky="w", padx=(0, 12), pady=(0, 4))
        self._selected_search = tk.StringVar(value="Select a saved search to run or download.")
        ttk.Label(actions, textvariable=self._selected_search, anchor="w", width=1).grid(
            row=0, column=1, columnspan=3, sticky="ew", pady=(0, 4)
        )
        ttk.Label(actions, text="Downloads folder").grid(row=1, column=0, sticky="w")
        self._dest = ttk.Entry(actions, width=20)
        self._dest.grid(row=1, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(actions, text="Browse...", command=self._on_browse).grid(row=1, column=2, padx=(0, 8))
        self._download_dockets = ttk.Button(actions, text="Download dockets + case files", command=self._on_print)
        self._download_dockets.grid(row=1, column=3)
        self._cancel_job = ttk.Button(actions, text="Cancel", command=self.cancel, state="disabled")
        self._cancel_job.grid(row=0, column=3, sticky="e")

        results = self._pages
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
            horizontal_scroll=True,
        )
        self._runs.grid(row=0, column=0, sticky="nsew")
        self._runs.on_select(self._on_run_selected)
        results.add(runs, text="Runs")
        self._runs_page = runs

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
            horizontal_scroll=True,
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
            horizontal_scroll=True,
        )
        self._cases.grid(row=0, column=0, sticky="nsew")
        results.add(cases, text="Cases last seen")

    def refresh(self) -> None:
        selected = self._searches.first_selected()
        self._searches.fill((), lambda r: r)
        self._selected_search.set("Select a saved search to run or download.")
        self._clear_results()
        session, case_id = self._shell.session, self._shell.case_id
        if self._editing is not None and (session is None or self._editing.case_id != case_id):
            self._end_edit()
        if session is None or case_id is None:
            return
        try:
            rows = self._docket.searches(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._searches.fill(rows, self._format_search)
        if selected is not None:
            self._searches.select_where(lambda s: s.id == selected.id)
        self._on_search_selected()

    # --- handlers: one interface call each --------------------------------- #

    @staticmethod
    def _reveal_field(canvas: tk.Canvas, form: ttk.Frame, widget: tk.Misc) -> None:
        top = widget.winfo_rooty() - form.winfo_rooty()
        bottom = top + widget.winfo_height()
        if top < canvas.canvasy(0):
            canvas.yview_moveto(top / max(1, form.winfo_height()))
        elif bottom > canvas.canvasy(canvas.winfo_height()):
            canvas.yview_moveto((bottom - canvas.winfo_height()) / max(1, form.winfo_height()))

    @staticmethod
    def _scroll_form(canvas: tk.Canvas, event: tk.Event) -> str:
        canvas.yview_scroll(-int(event.delta / 120), "units")
        return "break"

    def _on_open_browser(self) -> None:
        if self._portal_busy():
            return
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return
        self._status("Opening debug Chrome...")
        self.root.update_idletasks()
        try:
            self._docket.open_debug_browser(session)
        except AppError as exc:
            self._fail(exc)
            return
        self._status("Debug Chrome is ready. Complete any portal sign-in or CAPTCHA in Chrome, then run a saved search.")

    def _on_search_selected(self) -> None:
        search = self._searches.first_selected()
        self._selected_search.set(f"Selected: {search.label}" if search else "Select a saved search to run or download.")
        self._refresh_runs()
        self._refresh_cases()

    def _on_run_selected(self) -> None:
        self._refresh_changes()

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose where to save dockets and case files")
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
        dates: dict[str, date | None] = {}
        for name, field, caption in (
            ("start_date", self._start_date, "Filed from"),
            ("end_date", self._end_date, "Filed to"),
            ("dob_from", self._dob_from, "Birth date from"),
            ("dob_to", self._dob_to, "Birth date to"),
        ):
            try:
                dates[name] = _parse_search_date(field.get())
            except ValueError:
                self._status(f"{caption}: use YYYY-MM-DD or MM/DD/YYYY, or leave blank.")
                return
        params = SearchParams(
            mode=_MODES[self._mode.get()],
            bar_number=self._bar_number.get(),
            case_number=self._case_number.get(),
            first_name=self._first_name.get(),
            last_name=self._last_name.get(),
            status=self._case_status.get(),
            **dates,
        )
        editing = self._editing
        try:
            if editing is None:
                saved = self._docket.save_search(session, case_id, label, params, self._tracked_party.get(), _ROLES[self._role.get()])
            else:
                saved = self._docket.update_search(session, case_id, editing.id, label, params,
                                                   self._tracked_party.get(), _ROLES[self._role.get()])
        except AppError as exc:
            self._fail(exc)
            return
        if editing is None:
            self._status(f"Saved search {saved.id}: {saved.label}.")
        else:
            self._end_edit()
            self._status(f"Updated search {saved.id}: {saved.label}.")
        self.refresh()
        self._searches.select_where(lambda s: s.id == saved.id)
        self._on_search_selected()
        self._pages.select(self._saved_page)

    def _on_edit(self) -> None:
        if self.busy:
            return
        search = self._searches.first_selected()
        if search is None:
            self._status("Select a saved search first.")
            return
        p = search.params
        self._label.set(search.label)
        self._mode.set(next(k for k, v in _MODES.items() if v is p.mode))
        for field, text in (
            (self._bar_number, p.bar_number), (self._case_number, p.case_number),
            (self._first_name, p.first_name), (self._last_name, p.last_name),
            (self._dob_from, fmt_date(p.dob_from)), (self._dob_to, fmt_date(p.dob_to)),
            (self._start_date, fmt_date(p.start_date)), (self._end_date, fmt_date(p.end_date)),
            (self._case_status, p.status), (self._tracked_party, search.tracked_party),
        ):
            field.set(text)
        self._role.set(next(k for k, v in _ROLES.items() if v is search.tracked_party_role))
        self._editing = search
        self._pages.tab(self._new_search_page, text="Edit search")
        self._save_search.configure(text="Save changes")
        self._cancel_edit.pack(side="right", padx=(0, 8))
        self._pages.select(self._new_search_page)
        self._status(f"Editing search {search.id}: {search.label}. Runs and history are kept.")

    def _end_edit(self) -> None:
        """Leave edit mode and clear the form back to a new search."""
        self._editing = None
        for field in (self._label, self._bar_number, self._case_number, self._first_name, self._last_name,
                      self._dob_from, self._dob_to, self._start_date, self._end_date, self._case_status,
                      self._tracked_party):
            field.clear()
        self._mode.current(0)
        self._role.current(0)
        self._pages.tab(self._new_search_page, text="New search")
        self._save_search.configure(text="Save search")
        self._cancel_edit.pack_forget()

    def _on_delete(self) -> None:
        if self._portal_busy():
            return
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
        if self._portal_busy():
            return
        context = self._context()
        search = self._searches.first_selected()
        if context is None:
            return
        if search is None:
            self._status("Select a saved search first.")
            return
        session, case_id = context
        if self._worker:
            self._start_job(session, case_id, search)
            return
        try:
            run = self._docket.run(session, case_id, search.id, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha)
        except IncompleteCollectionError as exc:
            self._on_search_selected()
            if exc.run is not None:
                self._runs.select_where(lambda r: r.id == exc.run.id)
                self._refresh_changes()
                self._pages.select(self._runs_page)
            self._fail(exc)
            return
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
        self._pages.select(self._runs_page)

    def _on_print(self) -> None:
        if self._portal_busy():
            return
        context = self._context()
        search = self._searches.first_selected()
        if context is None:
            return
        if search is None:
            self._status("Select a saved search first.")
            return
        dest = self._dest.get().strip()
        if not dest:
            self._status("Choose the folder to save dockets and case files into.")
            return
        session, case_id = context
        if self._worker:
            self._start_job(session, case_id, search, dest)
            return
        try:
            result = self._docket.print_dockets(session, case_id, search.id, dest, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(self._print_summary(result))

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
        from src.ui.widgets import captcha_prompt
        captcha_prompt(self.root, self._status)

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
            text = "Filing dates"
        for label, start, end in (("filed", p.start_date, p.end_date), ("birth", p.dob_from, p.dob_to)):
            if start or end:
                text += f"; {label} {fmt_date(start) or 'any'} to {fmt_date(end) or 'any'}"
        return f"{text} [{p.status}]" if p.status else text

    def _format_search(self, s: SavedSearch) -> tuple[str, ...]:
        role = next((label for label, value in _ROLES.items() if value == s.tracked_party_role), "")
        return (str(s.id), s.label, s.params.mode.value, self._criteria(s.params), s.tracked_party, role, fmt_dt(s.last_run_at))

    @staticmethod
    def _format_run(r: SearchRun) -> tuple[str, ...]:
        return (str(r.id), fmt_dt(r.started_at), r.status.value, str(r.cases_seen), str(r.changes_found), r.error)

    @staticmethod
    def _format_change(c: ChangeRecord) -> tuple[str, ...]:
        return (c.case_number, c.change_type.value, c.old_value, c.new_value, fmt_dt(c.detected_at))

    @staticmethod
    def _format_case(c: CaseRecord) -> tuple[str, ...]:
        return (c.case_number, c.style, c.case_type, c.status, fmt_date(c.filed_date), c.judge, str(len(c.events)), fmt_dt(c.last_seen_at))
