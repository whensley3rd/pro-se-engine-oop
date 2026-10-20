"""Schedule tab: when the case's saved docket searches re-run on their own.

The scheduler decides what is due; this tab only asks. "Run if due" is the
same call a container poll would make, exposed so the human can see what
the scheduler would do right now.

A one-minute poll is the unattended path: a case can come due while
nobody is watching, and the run starts itself.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from contracts import (
    DOCKET_PHASE_CASE,
    DOCKET_PHASE_SEARCH,
    SCHEDULE_PHASE_SEARCH,
    AppError,
    DocketScheduler,
    ScheduledRun,
    ScheduleSettings,
    ScheduleState,
)

from src.ui.screens.base import Field, Screen, Shell, Table, bring_to_front, fmt_dt, parse_int

_PHASES = {
    SCHEDULE_PHASE_SEARCH: "Scheduled search",
    DOCKET_PHASE_SEARCH: "Searching the portal",
    DOCKET_PHASE_CASE: "Fetching case",
}


_POLL_MS = 60_000  # how often the unattended poll checks for due runs


class ScheduleScreen(Screen):
    title = "Schedule"

    def __init__(self, parent: tk.Misc, shell: Shell, scheduler: DocketScheduler) -> None:
        self._scheduler = scheduler
        self._running = False
        self._poll_after: str | None = None
        super().__init__(parent, shell)
        self._poll_after = self.after(_POLL_MS, self._poll)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        settings = ttk.LabelFrame(self, text="Settings for this case", padding=8)
        settings.grid(row=0, column=0, sticky="ew")
        settings.columnconfigure(1, weight=1)
        self._enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(settings, text="Re-run the saved searches automatically", variable=self._enabled).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=2
        )
        self._min = Field(settings, 1, "Shortest wait (minutes)", width=10)
        self._max = Field(settings, 2, "Longest wait (minutes)", width=10)
        ttk.Button(settings, text="Save schedule", command=self._on_configure).grid(row=3, column=1, sticky="e", pady=(8, 0))
        ttk.Label(
            settings,
            text="Each wait is a whole number of minutes drawn at random between the two, so the portal never "
            "sees a fixed rhythm. The shortest allowed wait is 5 minutes.",
            wraplength=820,
            justify="left",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))

        actions = ttk.Frame(self)
        actions.grid(row=1, column=0, sticky="ew", pady=8)
        for label, command in (("Run now", self._on_run_now), ("Run if due", self._on_run_due), ("Refresh", self.refresh)):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(0, 8))
        self._state = ttk.Label(actions, text="", justify="left")
        self._state.pack(side="left", padx=(16, 0))

        box = ttk.LabelFrame(self, text="Batches (newest first)", padding=8)
        box.grid(row=2, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self._history = Table(
            box,
            (
                ("id", "Batch", 60),
                ("started", "Started", 140),
                ("finished", "Finished", 140),
                ("status", "Status", 80),
                ("searches", "Searches run", 90),
                ("failed", "Failed", 60),
                ("changes", "Changes", 70),
                ("runs", "Search runs", 200),
            ),
            height=10,
            stretch=("runs",),
        )
        self._history.grid(row=0, column=0, sticky="nsew")

    def refresh(self) -> None:
        self._history.fill((), lambda r: r)
        self._state.configure(text="")
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            state = self._scheduler.state(session, case_id)
            rows = self._scheduler.history(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._render_state(state)
        self._history.fill(rows, self._format_run)

    # --- handlers: one interface call each --------------------------------- #

    def _on_configure(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        try:
            settings = ScheduleSettings(
                enabled=bool(self._enabled.get()),
                min_interval_minutes=parse_int(self._min.get(), ScheduleSettings().min_interval_minutes),
                max_interval_minutes=parse_int(self._max.get(), ScheduleSettings().max_interval_minutes),
            )
        except ValueError:
            self._status("Waits must be whole numbers of minutes.")
            return
        try:
            state = self._scheduler.configure(session, case_id, settings)
        except AppError as exc:
            self._fail(exc)
            return
        self._render_state(state)
        if state.next_run_at is None:
            self._status("Schedule saved and disabled.")
        else:
            self._status(f"Schedule saved. Next run {fmt_dt(state.next_run_at)}.")

    def _on_run_now(self) -> None:
        if self._running:
            self._status("A run is already in progress.")
            return
        if getattr(self._shell, "docket_busy", lambda: False)():
            self._status("Wait for docket work to finish, or cancel it on the Docket tab.")
            return
        context = self._context()
        if context is None:
            return
        session, case_id = context
        self._running = True
        try:
            run = self._scheduler.run_now(session, case_id, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha)
        except AppError as exc:
            self._fail(exc)
            self.refresh()
            return
        finally:
            self._running = False
        self._status(self._describe(run))
        self.refresh()

    def _on_run_due(self) -> None:
        if self._running:
            self._status("A run is already in progress.")
            return
        if getattr(self._shell, "docket_busy", lambda: False)():
            self._status("Wait for docket work to finish, or cancel it on the Docket tab.")
            return
        context = self._context()
        if context is None:
            return
        session, case_id = context
        self._running = True
        try:
            run = self._scheduler.run_due(session, case_id, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha)
        except AppError as exc:
            self._fail(exc)
            self.refresh()
            return
        finally:
            self._running = False
        self._status("Nothing is due." if run is None else self._describe(run))
        self.refresh()

    def _poll(self) -> None:
        """Run every case that has come due, then re-arm. The unattended path."""
        self._poll_after = self.after(_POLL_MS, self._poll)
        if self._running or getattr(self._shell, "docket_busy", lambda: False)():
            return
        session = self._shell.session
        if session is None:
            return
        self._running = True
        try:
            for case_id in self._shell.case_ids:
                run = self._scheduler.run_due(
                    session, case_id, on_progress=self._progress(_PHASES), on_captcha=self._on_captcha
                )
                if run is not None:
                    self._status(self._describe(run))
        except AppError as exc:
            self._fail(exc)
        finally:
            self._running = False
        self.refresh()


    def _on_captcha(self) -> None:
        """Blocks until the human says the CAPTCHA in the browser is solved."""
        from src.ui.widgets import captcha_prompt
        captcha_prompt(self.root, self._status)

    # --- rendering ---------------------------------------------------------- #

    def _render_state(self, state: ScheduleState) -> None:
        s = state.settings
        self._enabled.set(s.enabled)
        self._min.set(str(s.min_interval_minutes))
        self._max.set(str(s.max_interval_minutes))
        next_run = "disabled" if state.next_run_at is None else f"next run {fmt_dt(state.next_run_at)}"
        last = "no batch yet" if state.last_run is None else f"last batch {fmt_dt(state.last_run.finished_at)} ({state.last_run.status.value})"
        self._state.configure(text=f"Schedule {next_run}; {last}.")

    @staticmethod
    def _describe(run: ScheduledRun) -> str:
        return (
            f"Batch {run.id} {run.status.value}: {run.searches_run} search(es) run, {run.searches_failed} failed, "
            f"{run.changes_found} change(s) found."
        )

    @staticmethod
    def _format_run(r: ScheduledRun) -> tuple[str, ...]:
        return (
            str(r.id),
            fmt_dt(r.started_at),
            fmt_dt(r.finished_at),
            r.status.value,
            str(r.searches_run),
            str(r.searches_failed),
            str(r.changes_found),
            ", ".join(str(i) for i in r.run_ids),
        )
