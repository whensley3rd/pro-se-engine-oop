"""Shared plumbing for the screens: the shell protocol, the screen base
class, a scrolling table and the display formatters.

Display formatting lives here and in the screens, nowhere else: features
return raw data and this layer decides how it reads.
"""

from __future__ import annotations

import tkinter as tk
from datetime import date, datetime
from tkinter import ttk
from typing import Any, Callable, Iterable, Protocol, Sequence

from contracts import Progress, ProgressCallback, Session


class Shell(Protocol):
    """What a screen may ask of the window that hosts it."""

    @property
    def root(self) -> tk.Tk: ...

    @property
    def session(self) -> Session | None: ...

    @property
    def case_id(self) -> int | None: ...

    def set_status(self, text: str) -> None: ...

    def fail(self, exc: BaseException) -> None: ...


class Screen(ttk.Frame):
    """One notebook tab.

    Subclasses build their widgets in ``_build`` and re-read what they show in
    ``refresh``, which the shell calls whenever the selected case changes.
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

        def on_progress(p: Progress) -> None:
            label = labels.get(p.phase, p.phase)
            count = f" {p.done}/{p.total}" if p.total else f" {p.done}"
            current = f": {p.current}" if p.current else ""
            self._shell.set_status(f"{label}{count}{current}")
            self.root.update_idletasks()

        return on_progress


class Table(ttk.Frame):
    """A headings-only ``Treeview`` with a scrollbar that remembers the object
    behind each row, so handlers get data back instead of display strings."""

    def __init__(
        self,
        parent: tk.Misc,
        columns: Sequence[tuple[str, str, int]],
        height: int = 8,
        selectmode: str = "browse",
        stretch: Sequence[str] = (),
    ) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(self, columns=[c[0] for c in columns], show="headings", height=height, selectmode=selectmode)
        for cid, label, width in columns:
            self.tree.heading(cid, text=label)
            self.tree.column(cid, width=width, stretch=cid in stretch, anchor="w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=bar.set)
        self._items: dict[str, Any] = {}

    def fill(self, items: Iterable[Any], row: Callable[[Any], tuple]) -> None:
        self.tree.delete(*self.tree.get_children())
        self._items.clear()
        for item in items:
            self._items[self.tree.insert("", "end", values=row(item))] = item

    def selected(self) -> list[Any]:
        return [self._items[i] for i in self.tree.selection() if i in self._items]

    def first_selected(self) -> Any | None:
        chosen = self.selected()
        return chosen[0] if chosen else None

    def select_where(self, keep: Callable[[Any], bool]) -> None:
        self.tree.selection_set([iid for iid, item in self._items.items() if keep(item)])

    def select_all(self) -> None:
        self.tree.selection_set(list(self._items))

    def items(self) -> list[Any]:
        return list(self._items.values())

    def rows(self) -> list[tuple]:
        return [tuple(self.tree.item(i, "values")) for i in self.tree.get_children()]

    def on_select(self, callback: Callable[[], None]) -> None:
        self.tree.bind("<<TreeviewSelect>>", lambda _e: callback())


class Field:
    """A labelled entry on a grid form; ``get`` returns the stripped text."""

    def __init__(self, parent: tk.Misc, row: int, label: str, width: int = 40, show: str = "") -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2, padx=(0, 8))
        self.entry = ttk.Entry(parent, width=width, show=show)
        self.entry.grid(row=row, column=1, sticky="ew", pady=2)

    def get(self) -> str:
        return self.entry.get().strip()

    def set(self, text: str) -> None:
        self.entry.delete(0, "end")
        self.entry.insert(0, text)

    def clear(self) -> None:
        self.entry.delete(0, "end")


# --------------------------------------------------------------------------- #
# Display formatting
# --------------------------------------------------------------------------- #


def fmt_dt(value: datetime | None) -> str:
    return "" if value is None else value.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def fmt_date(value: date | None) -> str:
    return "" if value is None else value.isoformat()


def parse_date(text: str) -> date | None:
    """ISO date or empty. Raises ``ValueError`` on anything else."""
    text = text.strip()
    return date.fromisoformat(text) if text else None


def parse_int(text: str, default: int = 0) -> int:
    """A non-negative integer or ``default`` for empty text. Raises ``ValueError``."""
    text = text.strip()
    if not text:
        return default
    value = int(text)
    if value < 0:
        raise ValueError(text)
    return value


def split_list(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())
