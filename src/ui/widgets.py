"""Widgets and display formatters shared by the screens and the dialogs.

Lives outside the ``screens`` package so a dialog can use the table
without importing every screen. Display formatting lives here and in the
screens, nowhere else: features return raw data and this layer decides how
it reads.
"""

from __future__ import annotations

import tkinter as tk
from datetime import date, datetime
from tkinter import ttk
from typing import Any, Callable, Iterable, Sequence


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
        horizontal_scroll: bool = False,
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
        if horizontal_scroll:
            horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
            horizontal.grid(row=1, column=0, sticky="ew")
            self.tree.configure(xscrollcommand=horizontal.set)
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


def bring_to_front(widget: tk.Misc) -> None:
    """Raise the widget's window above the browser and beep, so a blocking
    prompt parented to it is seen. Topmost is only toggled, never kept, so
    the human can still click back into Chrome."""
    window = widget.winfo_toplevel()
    window.deiconify()
    window.lift()
    window.attributes("-topmost", True)
    window.update_idletasks()
    window.attributes("-topmost", False)
    window.focus_force()
    window.bell()


# --------------------------------------------------------------------------- #
# Display formatting and syntax parsing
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


def captcha_prompt(root, status=None) -> None:
    """Block until the human confirms the CAPTCHA in Chrome is solved.

    A non-modal Toplevel rather than messagebox: no modal grab, so the rest of
    the window stays usable while a run waits, and the prompt stays on screen
    until it is answered. wait_variable runs a nested event loop, so the run
    resumes the instant the button is pressed.
    """
    if status is not None:
        status("Waiting for you: solve the CAPTCHA in Chrome, then click Continue.")
    bring_to_front(root)

    win = tk.Toplevel(root)
    win.title("CAPTCHA required")
    win.transient(root)
    win.resizable(False, False)
    win.columnconfigure(0, weight=1)
    ttk.Label(
        win,
        justify="left",
        text=(
            "The portal is showing a CAPTCHA. "
            "Solve it in the browser window, then click Continue."
        ),
    ).grid(row=0, column=0, sticky="w", padx=14, pady=(14, 10))
    done = tk.BooleanVar(master=win, value=False)
    ttk.Button(win, text="Continue", command=lambda: done.set(True)).grid(
        row=1, column=0, sticky="e", padx=14, pady=(0, 12)
    )
    win.protocol("WM_DELETE_WINDOW", lambda: done.set(True))
    win.update_idletasks()
    win.geometry(f"+{max(root.winfo_rootx() + 60, 0)}+{max(root.winfo_rooty() + 60, 0)}")
    win.lift()
    try:
        win.wait_variable(done)
    finally:
        if win.winfo_exists():
            win.destroy()
