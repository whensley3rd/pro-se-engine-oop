"""Shared plumbing for the screens: the shell protocol and the screen base
class. The widgets and formatters they share with the dialogs live in
``src.ui.widgets`` and are re-exported here for the screens' convenience.
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Protocol

from contracts import Progress, ProgressCallback, Session

from src.ui.widgets import Field, Table, bring_to_front, fmt_date, fmt_dt, parse_date, parse_int, split_list

__all__ = [
    "Shell",
    "Screen",
    "Table",
    "Field",
    "bring_to_front",
    "fmt_dt",
    "fmt_date",
    "parse_date",
    "parse_int",
    "split_list",
]


class Shell(Protocol):
    """What a screen may ask of the window that hosts it."""

    @property
    def root(self) -> tk.Tk: ...

    @property
    def session(self) -> Session | None: ...

    @property
    def case_id(self) -> int | None: ...

    @property
    def case_ids(self) -> list[int]: ...

    def set_status(self, text: str) -> None: ...

    def fail(self, exc: BaseException) -> None: ...


class Screen(ttk.Frame):
    """One notebook tab.

    Subclasses build their widgets in ``_build`` and re-read what they show in
    ``refresh``, which the shell calls whenever the selected case changes or
    the tab is selected.
    """

    title: str = "Screen"

    def __init__(self, parent: tk.Misc, shell: Shell) -> None:
        super().__init__(parent, padding=12)
        self._shell = shell
        self._build()

    def _build(self) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        """Re-read everything shown from the services (no-op by default)."""

    # --- shell shortcuts ---------------------------------------------------- #

    @property
    def root(self) -> tk.Tk:
        return self._shell.root

    def _context(self) -> tuple[Session, int] | None:
        """The session and case every per-case call needs, or ``None`` after
        telling the user what is missing."""
        session, case_id = self._shell.session, self._shell.case_id
        if session is None:
            self._status("Log in first.")
            return None
        if case_id is None:
            self._status("Select or create a case first.")
            return None
        return session, case_id

    def _status(self, text: str) -> None:
        self._shell.set_status(text)

    def _fail(self, exc: BaseException) -> None:
        self._shell.fail(exc)

    def _progress(self, labels: dict[str, str]) -> ProgressCallback:
        """A progress callback that shows the tick in the status bar. Calls
        run on the Tk thread, so a redraw is enough to keep the window live."""

        started = time.monotonic()

        def on_progress(p: Progress) -> None:
            label = labels.get(p.phase, p.phase)
            count = f" {p.done}/{p.total}" if p.total else f" {p.done}"
            current = f": {p.current}" if p.current else ""
            left = _time_left(time.monotonic() - started, p.done_bytes, p.total_bytes)
            self._shell.set_status(f"{label}{count}{left}{current}")
            self.root.update_idletasks()

        return on_progress


def _time_left(elapsed: float, done_bytes: int, total_bytes: int) -> str:
    """`` (~Xm Ys remaining)`` extrapolated from the bytes done so far, or
    empty when the feature reports no bytes or nothing is done yet."""
    if not total_bytes or done_bytes <= 0 or done_bytes >= total_bytes:
        return ""
    seconds = round(elapsed * (total_bytes - done_bytes) / done_bytes)
    minutes, seconds = divmod(seconds, 60)
    return f" (~{minutes}m {seconds:02d}s remaining)"
