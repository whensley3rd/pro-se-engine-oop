"""Classify tab: start, step, resume and resolve classifier runs.

A pause is shown in ``PauseDialog``; the human answers Skip, Reload or
Abort there, or closes the dialog and the run stays paused until they open
it again with "Resolve pause". Nothing here continues a run by itself.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import (
    AppError,
    Classifier,
    ClassifierRun,
    PausePayload,
    Resolution,
    RunStatus,
    SessionExpiredError,
    StepResult,
)

from src.ui.pause_dialog import PauseDialog, describe_reason
from contracts.rule_authoring import RuleAuthoring
from src.ui.rule_authoring_dialog import RuleAuthoringDialog
from src.ui.screens.base import Screen, Shell, Table, fmt_dt


class ClassifyScreen(Screen):
    title = "Classify"

    def __init__(
        self, parent: tk.Misc, shell: Shell, classifier: Classifier,
        rule_authoring: RuleAuthoring | None = None,
    ) -> None:
        self._classifier = classifier
        self._rule_authoring = rule_authoring
        self._run_id: str | None = None
        #: Cached pauses for runs seen in this screen; reopened runs are
        #: fetched from the classifier when the human chooses Resolve pause.
        self._pauses: dict[str, PausePayload] = {}
        super().__init__(parent, shell)

    @property
    def _pending(self) -> PausePayload | None:
        """The pause the selected run is waiting on, if any."""
        return self._pauses.get(self._run_id) if self._run_id else None

    def _remember(self, run_id: str, pause: PausePayload | None) -> None:
        if pause is None:
            self._pauses.pop(run_id, None)
        else:
            self._pauses[run_id] = pause

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        buttons = ttk.Frame(self)
        buttons.grid(row=0, column=0, sticky="w", pady=(0, 8))
        for label, command in (
            ("Start run", self._on_start),
            ("Step", self._on_step),
            ("Resume", self._on_resume),
            ("Resolve pause...", self._on_resolve_pause),
            ("Refresh", self.refresh),
        ):
            ttk.Button(buttons, text=label, command=command).pack(side="left", padx=(0, 8))
        ttk.Label(
            self,
            text="Start creates a run over every queued or OCR-problem file. Step processes files until the classifier pauses or "
            "finishes. A pause is yours to resolve: skip the file, reload after editing rules, or abort.",
            wraplength=820,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(0, 8))

        box = ttk.LabelFrame(self, text="Runs (newest first)", padding=8)
        box.grid(row=2, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self._runs = Table(
            box,
            (
                ("run_id", "Run", 70),
                ("status", "Status", 80),
                ("progress", "Processed", 90),
                ("paused", "Paused at", 90),
                ("counts", "Proposals by status", 300),
                ("started", "Started", 140),
                ("finished", "Finished", 140),
            ),
            height=10,
            stretch=("counts",),
        )
        self._runs.grid(row=0, column=0, sticky="nsew")
        self._runs.on_select(self._on_run_selected)

        self._current = ttk.Label(self, text="No run selected.", justify="left", wraplength=820)
        self._current.grid(row=3, column=0, sticky="w", pady=(8, 0))

    def refresh(self) -> None:
        self._runs.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._classifier.runs(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._runs.fill(rows, self._format_run)
        paused = {r.run_id for r in rows if r.status is RunStatus.PAUSED}
        self._pauses = {run_id: p for run_id, p in self._pauses.items() if run_id in paused}
        if self._run_id not in {r.run_id for r in rows}:
            self._run_id = None
        if self._run_id is not None:
            self._runs.select_where(lambda r: r.run_id == self._run_id)
        self._render_current(next((r for r in rows if r.run_id == self._run_id), None))

    # --- handlers: one interface call each --------------------------------- #

    def _on_run_selected(self) -> None:
        run = self._runs.first_selected()
        if run is not None:
            self._run_id = run.run_id
        self._render_current(run)

    def _on_start(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        try:
            run = self._classifier.start(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._run_id = run.run_id
        self._status(f"Run {run.run_id} started over {run.total} queued file(s). Click Step to begin.")
        self.refresh()

    def _on_step(self) -> None:
        context = self._selected()
        if context is None:
            return
        session, run_id = context
        try:
            result = self._classifier.step(session, run_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._after_result(result)

    def _on_resume(self) -> None:
        context = self._selected()
        if context is None:
            return
        session, run_id = context
        try:
            result = self._classifier.resume(session, run_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._after_result(result)

    def _on_resolve_pause(self) -> None:
        context = self._selected()
        if context is None:
            return
        session, run_id = context
        try:
            pause = self._classifier.pending_pause(session, run_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._remember(run_id, pause)
        self._present_pause()

    def _resolve(self, resolution: Resolution) -> PausePayload | None:
        """Answer the current pause. Returns the next pause to show, or
        ``None`` when the dialog should close. Called by ``PauseDialog``."""
        context = self._selected()
        if context is None:
            return None
        session, run_id = context
        try:
            result = self._classifier.resolve(session, run_id, resolution)
        except AppError as exc:
            self._fail(exc)
            return None if isinstance(exc, SessionExpiredError) else self._pending
        self._after_result(result, present=False)
        return self._pending

    # --- rendering ---------------------------------------------------------- #

    def _selected(self) -> tuple | None:
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return None
        if self._run_id is None:
            self._status("Start a run or select one from the list first.")
            return None
        return session, self._run_id

    def _after_result(self, result: StepResult, present: bool = True) -> None:
        run = result.run
        self._remember(run.run_id, result.pause)
        if result.pause is not None:
            p = result.pause
            self._status(f"Run {run.run_id} paused at {p.file_id} ({p.position}/{p.total}): {describe_reason(p)}")
        elif run.status is RunStatus.COMPLETE:
            self._status(f"Run {run.run_id} complete: {run.processed} file(s) processed.")
        elif run.status is RunStatus.ABORTED:
            self._status(f"Run {run.run_id} aborted at {run.paused_at_file_id}. Resume continues from that file.")
        else:
            self._status(f"Run {run.run_id} is {run.status.value}.")
        self.refresh()
        if present and result.pause is not None:
            self._present_pause()

    def _present_pause(self) -> None:
        """Open the pause dialog for the pending payload and wait for it."""
        assert self._pending is not None
        if self._rule_authoring is None:
            PauseDialog(self.root, self._pending, self._resolve).show()
        else:
            PauseDialog(self.root, self._pending, self._resolve, author=self._author_rule).show()

    def _author_rule(self, parent: tk.Misc) -> None:
        context = self._context()
        if context is None or self._run_id is None or self._rule_authoring is None:
            return
        session, case_id = context
        RuleAuthoringDialog(
            parent, session, case_id, self._run_id, self._rule_authoring,
        ).show()

    def _render_current(self, run: ClassifierRun | None) -> None:
        if run is None:
            self._current.configure(text="No run selected.")
            return
        tail = ""
        if self._pending is not None:
            tail = f"  Waiting on {self._pending.file_id}: {describe_reason(self._pending)}"
        self._current.configure(
            text=f"Run {run.run_id}: {run.status.value}, {run.processed}/{run.total} processed.{tail}"
        )

    @staticmethod
    def _format_run(r: ClassifierRun) -> tuple[str, str, str, str, str, str, str]:
        counts = ", ".join(f"{status.value} {n}" for status, n in r.counts)
        return (
            r.run_id,
            r.status.value,
            f"{r.processed}/{r.total}",
            r.paused_at_file_id or "",
            counts,
            fmt_dt(r.started_at),
            fmt_dt(r.finished_at),
        )
