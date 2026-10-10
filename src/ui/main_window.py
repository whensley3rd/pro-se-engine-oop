"""The main window: layout, event binding, and view state.

Everything the user can do here ends in exactly one call on an injected
``contracts`` service. This module parses input and renders output; it never
computes, stores, or fetches anything itself.

Feature calls run synchronously on the Tk thread. If an implementation turns
out to be slow (network, big DB, a 4,000-file intake) the fix is to push the
call into a worker thread *here*, not to make the feature module aware of Tk.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import (
    AppError,
    CaseRegistry,
    DataProcessor,
    FileIntake,
    FileRecord,
    IntakeBatch,
    ProcessingResult,
    Session,
    SessionExpiredError,
    SourceContext,
    UserAuthenticator,
)
from src.ui.errors import describe_error


def parse_numbers(text: str) -> list[float]:
    """Turn ``"1, 2.5 3"`` into ``[1.0, 2.5, 3.0]``. Raises ValueError on junk.

    Syntax validation belongs to the UI; *domain* validation (e.g. "no
    values") belongs to the processor, which raises ``EmptyInputError``.
    """
    tokens = [t for t in text.replace(",", " ").split() if t]
    return [float(t) for t in tokens]


_FILE_COLUMNS = ("file_id", "filename", "medium", "queue", "size", "sha256")


class MainWindow:
    """Top-level application window.

    Args:
        authenticator: Any ``UserAuthenticator`` implementation.
        processor: Any ``DataProcessor`` implementation (template demo tab).
        cases: Any ``CaseRegistry`` implementation.
        intake: Any ``FileIntake`` implementation.
        title: Window title.
    """

    def __init__(
        self,
        authenticator: UserAuthenticator,
        processor: DataProcessor,
        cases: CaseRegistry,
        intake: FileIntake,
        title: str = "Pro Se Engine",
    ) -> None:
        self._auth = authenticator
        self._proc = processor
        self._cases = cases
        self._intake = intake
        self._session: Session | None = None
        self._case_id: int | None = None
        self._case_ids: list[int] = []

        self._root = tk.Tk()
        self._root.title(title)
        self._root.minsize(760, 520)

        self._status = tk.StringVar(value="Not logged in.")
        self._build_login_frame()
        self._build_main_frame()
        self._build_status_bar()
        self._show_login()

    # ------------------------------------------------------------------ #
    # Public API (what main.py calls)
    # ------------------------------------------------------------------ #

    def start(self) -> None:
        """Run the Tk event loop until the window closes."""
        self._root.mainloop()

    def destroy(self) -> None:
        """Tear the window down without running the loop (used by tests)."""
        self._root.destroy()

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #

    def _build_login_frame(self) -> None:
        f = self._login_frame = ttk.Frame(self._root, padding=16)
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text="Username").grid(row=0, column=0, sticky="w", pady=4)
        self._username = ttk.Entry(f)
        self._username.grid(row=0, column=1, sticky="ew", pady=4)

        ttk.Label(f, text="Password").grid(row=1, column=0, sticky="w", pady=4)
        self._password = ttk.Entry(f, show="*")
        self._password.grid(row=1, column=1, sticky="ew", pady=4)

        buttons = ttk.Frame(f)
        buttons.grid(row=2, column=0, columnspan=2, pady=(12, 0))
        ttk.Button(buttons, text="Login", command=self._on_login).pack(side="left", padx=4)
        ttk.Button(buttons, text="Register", command=self._on_register).pack(side="left", padx=4)

        self._password.bind("<Return>", lambda _e: self._on_login())

    def _build_main_frame(self) -> None:
        f = self._main_frame = ttk.Frame(self._root, padding=16)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(1, weight=1)

        header = ttk.Frame(f)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self._whoami = ttk.Label(header, text="")
        self._whoami.grid(row=0, column=0, sticky="w")
        ttk.Button(header, text="Logout", command=self._on_logout).grid(row=0, column=1, sticky="e")

        self._tabs = ttk.Notebook(f)
        self._tabs.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        self._tabs.add(self._build_intake_tab(self._tabs), text="Intake")
        self._tabs.add(self._build_numbers_tab(self._tabs), text="Numbers (demo)")

    def _build_intake_tab(self, parent: ttk.Notebook) -> ttk.Frame:
        f = ttk.Frame(parent, padding=12)
        f.columnconfigure(1, weight=1)
        f.rowconfigure(3, weight=1)

        # Row 0: case picker + new case
        ttk.Label(f, text="Case").grid(row=0, column=0, sticky="w", pady=4)
        case_row = ttk.Frame(f)
        case_row.grid(row=0, column=1, sticky="ew", pady=4)
        case_row.columnconfigure(0, weight=1)
        case_row.columnconfigure(2, weight=1)
        self._case_box = ttk.Combobox(case_row, state="readonly")
        self._case_box.grid(row=0, column=0, sticky="ew")
        self._case_box.bind("<<ComboboxSelected>>", lambda _e: self._on_case_selected())
        ttk.Button(case_row, text="Refresh", command=self._refresh_cases).grid(row=0, column=1, padx=(8, 16))
        self._new_case = ttk.Entry(case_row)
        self._new_case.grid(row=0, column=2, sticky="ew")
        ttk.Button(case_row, text="New case", command=self._on_new_case).grid(row=0, column=3, padx=(8, 0))
        self._new_case.bind("<Return>", lambda _e: self._on_new_case())

        # Row 1: folder + source + run
        ttk.Label(f, text="Originals folder").grid(row=1, column=0, sticky="w", pady=4)
        folder_row = ttk.Frame(f)
        folder_row.grid(row=1, column=1, sticky="ew", pady=4)
        folder_row.columnconfigure(0, weight=1)
        self._folder = ttk.Entry(folder_row)
        self._folder.grid(row=0, column=0, sticky="ew")
        ttk.Button(folder_row, text="Browse...", command=self._on_browse).grid(row=0, column=1, padx=(8, 16))
        ttk.Label(folder_row, text="Source").grid(row=0, column=2)
        self._source = ttk.Combobox(folder_row, state="readonly", width=16, values=[s.value for s in SourceContext])
        self._source.set(SourceContext.LOCAL_DISK.value)
        self._source.grid(row=0, column=3, padx=(4, 16))
        ttk.Button(folder_row, text="Run intake", command=self._on_intake).grid(row=0, column=4)

        # Row 2: last batch summary
        self._batch_summary = ttk.Label(f, text="", justify="left")
        self._batch_summary.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 4))

        # Row 3: file inventory
        box = ttk.LabelFrame(f, text="File inventory", padding=8)
        box.grid(row=3, column=0, columnspan=2, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self._files = ttk.Treeview(box, columns=_FILE_COLUMNS, show="headings", height=12)
        for col, label, width in (
            ("file_id", "File ID", 80),
            ("filename", "Original filename", 260),
            ("medium", "Medium", 90),
            ("queue", "Queue", 90),
            ("size", "Bytes", 80),
            ("sha256", "SHA-256", 200),
        ):
            self._files.heading(col, text=label)
            self._files.column(col, width=width, stretch=(col in ("filename", "sha256")))
        self._files.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(box, orient="vertical", command=self._files.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self._files.configure(yscrollcommand=scroll.set)
        ttk.Button(box, text="Refresh", command=self._refresh_files).grid(
            row=1, column=0, columnspan=2, sticky="e", pady=(8, 0)
        )
        return f

    def _build_numbers_tab(self, parent: ttk.Notebook) -> ttk.Frame:
        f = ttk.Frame(parent, padding=12)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(3, weight=1)

        ttk.Label(f, text="Numbers (comma or space separated)").grid(row=0, column=0, sticky="w", pady=(0, 2))
        entry_row = ttk.Frame(f)
        entry_row.grid(row=1, column=0, sticky="ew")
        entry_row.columnconfigure(0, weight=1)
        self._numbers = ttk.Entry(entry_row)
        self._numbers.grid(row=0, column=0, sticky="ew")
        ttk.Button(entry_row, text="Process", command=self._on_process).grid(row=0, column=1, padx=(8, 0))
        self._numbers.bind("<Return>", lambda _e: self._on_process())

        self._result = ttk.Label(f, text="", justify="left")
        self._result.grid(row=2, column=0, sticky="w", pady=8)

        hist_box = ttk.LabelFrame(f, text="History (newest first)", padding=8)
        hist_box.grid(row=3, column=0, sticky="nsew")
        hist_box.columnconfigure(0, weight=1)
        hist_box.rowconfigure(0, weight=1)
        self._history = tk.Listbox(hist_box, height=8, activestyle="none")
        self._history.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(hist_box, orient="vertical", command=self._history.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self._history.configure(yscrollcommand=scroll.set)
        ttk.Button(hist_box, text="Refresh", command=self._refresh_history).grid(
            row=1, column=0, columnspan=2, sticky="e", pady=(8, 0)
        )
        return f

    def _build_status_bar(self) -> None:
        bar = ttk.Label(self._root, textvariable=self._status, anchor="w", relief="sunken", padding=(8, 4))
        bar.pack(side="bottom", fill="x")

    # ------------------------------------------------------------------ #
    # View state
    # ------------------------------------------------------------------ #

    def _show_login(self) -> None:
        self._main_frame.pack_forget()
        self._login_frame.pack(fill="both", expand=True)
        self._password.delete(0, "end")
        self._username.focus_set()

    def _show_main(self) -> None:
        assert self._session is not None
        self._login_frame.pack_forget()
        self._main_frame.pack(fill="both", expand=True)
        self._whoami.configure(text=f"Logged in as {self._session.user.username}")
        self._result.configure(text="")
        self._numbers.delete(0, "end")
        self._batch_summary.configure(text="")
        self._refresh_cases()
        self._refresh_history()

    def _set_status(self, text: str) -> None:
        self._status.set(text)

    def _fail(self, exc: BaseException) -> None:
        """Every error path funnels through here so messaging stays in one place."""
        self._set_status(describe_error(exc))
        if isinstance(exc, SessionExpiredError):
            self._session = None
            self._case_id = None
            self._show_login()

    # ------------------------------------------------------------------ #
    # Event handlers: parse -> one interface call -> render
    # ------------------------------------------------------------------ #

    def _credentials(self) -> tuple[str, str]:
        return self._username.get().strip(), self._password.get()

    def _on_login(self) -> None:
        username, password = self._credentials()
        if not username or not password:
            self._set_status("Enter a username and password.")
            return
        try:
            self._session = self._auth.login(username, password)
        except AppError as exc:
            self._fail(exc)
            return
        self._set_status(f"Welcome, {self._session.user.username}.")
        self._show_main()

    def _on_register(self) -> None:
        username, password = self._credentials()
        if not username or not password:
            self._set_status("Enter a username and password.")
            return
        try:
            user = self._auth.register(username, password)
        except AppError as exc:
            self._fail(exc)
            return
        self._set_status(f"Account {user.username!r} created. You can log in now.")

    def _on_logout(self) -> None:
        if self._session is not None:
            self._auth.logout(self._session)  # idempotent by contract
        self._session = None
        self._case_id = None
        self._set_status("Logged out.")
        self._show_login()

    # --- cases ---------------------------------------------------------- #

    def _refresh_cases(self) -> None:
        if self._session is None:
            return
        try:
            rows = self._cases.cases(self._session)
        except AppError as exc:
            self._fail(exc)
            return
        self._case_ids = [c.id for c in rows]
        self._case_box.configure(values=[c.case_number for c in rows])
        if self._case_id in self._case_ids:
            self._case_box.current(self._case_ids.index(self._case_id))
        elif rows:
            self._case_id = rows[-1].id
            self._case_box.current(len(rows) - 1)
        else:
            self._case_id = None
            self._case_box.set("")
        self._refresh_files()

    def _on_case_selected(self) -> None:
        index = self._case_box.current()
        self._case_id = self._case_ids[index] if 0 <= index < len(self._case_ids) else None
        self._batch_summary.configure(text="")
        self._refresh_files()

    def _on_new_case(self) -> None:
        if self._session is None:
            self._show_login()
            return
        text = self._new_case.get().strip()
        if not text:
            self._set_status("Enter a case number, e.g. 20-CVD-6144.")
            return
        try:
            case = self._cases.create_case(self._session, text)
        except AppError as exc:
            self._fail(exc)
            return
        self._new_case.delete(0, "end")
        self._case_id = case.id
        self._set_status(f"Case {case.case_number} created.")
        self._refresh_cases()

    # --- intake --------------------------------------------------------- #

    def _on_browse(self) -> None:
        chosen = filedialog.askdirectory(parent=self._root, title="Choose the folder of originals")
        if chosen:
            self._folder.delete(0, "end")
            self._folder.insert(0, chosen)

    def _on_intake(self) -> None:
        if self._session is None:
            self._show_login()
            return
        if self._case_id is None:
            self._set_status("Select or create a case first.")
            return
        folder = self._folder.get().strip()
        if not folder:
            self._set_status("Choose the folder of originals to take in.")
            return
        source = SourceContext(self._source.get())
        try:
            batch = self._intake.intake(self._session, self._case_id, folder, source)
        except AppError as exc:
            self._fail(exc)
            return
        self._batch_summary.configure(text=self._format_batch(batch))
        self._set_status(f"Intake complete: {batch.files_new} new, {batch.files_updated} already known.")
        self._refresh_files()

    def _refresh_files(self) -> None:
        self._files.delete(*self._files.get_children())
        if self._session is None or self._case_id is None:
            return
        try:
            rows = self._intake.files(self._session, self._case_id, limit=500)
        except AppError as exc:
            self._fail(exc)
            return
        for r in rows:
            self._files.insert("", "end", values=self._format_file_row(r))

    # --- numbers (template demo) ---------------------------------------- #

    def _on_process(self) -> None:
        if self._session is None:
            self._show_login()
            return
        try:
            values = parse_numbers(self._numbers.get())
        except ValueError as exc:
            self._fail(exc)
            return
        try:
            result = self._proc.process(values, self._session)
        except AppError as exc:
            self._fail(exc)
            return
        self._result.configure(text=self._format_result(result))
        self._set_status(f"Processed {result.count} value(s).")
        self._numbers.delete(0, "end")
        self._refresh_history()

    def _refresh_history(self) -> None:
        if self._session is None:
            return
        try:
            rows = self._proc.history(self._session, limit=20)
        except AppError as exc:
            self._fail(exc)
            return
        self._history.delete(0, "end")
        for r in rows:
            self._history.insert("end", self._format_history_row(r))

    # ------------------------------------------------------------------ #
    # Rendering helpers (display formatting lives in the UI, nowhere else)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _format_batch(b: IntakeBatch) -> str:
        when = b.finished_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return (
            f"Batch {b.batch_id} at {when}: {b.files_seen} file(s) seen, {b.files_new} new, "
            f"{b.files_updated} already known, {b.files_deferred} deferred, "
            f"{b.files_ocr_problem} OCR problem(s).  Root: {b.root}"
        )

    @staticmethod
    def _format_file_row(r: FileRecord) -> tuple[str, str, str, str, str, str]:
        return (r.file_id, r.original_filename, r.medium.value, r.phase2_status.value, f"{r.byte_size:,}", r.sha256)

    @staticmethod
    def _format_result(r: ProcessingResult) -> str:
        return (
            f"Record #{r.record_id}: count={r.count}  total={r.total:g}  "
            f"mean={r.mean:.4g}  min={r.minimum:g}  max={r.maximum:g}"
        )

    @staticmethod
    def _format_history_row(r: ProcessingResult) -> str:
        when = r.created_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        return f"{when}  #{r.record_id}  n={r.count}  mean={r.mean:.4g}  [{r.minimum:g} .. {r.maximum:g}]"
