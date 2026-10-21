"""Mail tab: connect to the mailbox, search, and import messages into a folder."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, ttk

from contracts import (
    MAIL_PHASE_FETCH,
    MAIL_PHASE_WRITE,
    AppError,
    ImportedMessage,
    MailImporter,
    MailQuery,
    MailSummary,
)

from src.ui.screens.base import Field, Screen, Shell, Table, fmt_date, fmt_dt, parse_date, parse_int, split_list

_PHASES = {MAIL_PHASE_FETCH: "Fetching message", MAIL_PHASE_WRITE: "Writing message"}


class MailScreen(Screen):
    title = "Mail"

    def __init__(self, parent: tk.Misc, shell: Shell, mail: MailImporter) -> None:
        self._mail = mail
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=2)
        self.rowconfigure(4, weight=1)

        conn = ttk.LabelFrame(self, text="1. Connection", padding=8)
        conn.grid(row=0, column=0, sticky="ew")
        conn.columnconfigure(1, weight=1)
        ttk.Label(conn, text="OAuth client file").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._credentials = ttk.Entry(conn)
        self._credentials.grid(row=0, column=1, sticky="ew")
        ttk.Button(conn, text="Browse...", command=self._on_browse_credentials).grid(row=0, column=2, padx=(8, 8))
        ttk.Button(conn, text="Connect", command=self._on_connect).grid(row=0, column=3)
        ttk.Button(conn, text="Disconnect", command=self._on_disconnect).grid(row=0, column=4, padx=(8, 0))
        self._account = ttk.Label(conn, text="Not connected.")
        self._account.grid(row=1, column=0, columnspan=5, sticky="w", pady=(4, 0))

        query = ttk.LabelFrame(self, text="2. Search", padding=8)
        query.grid(row=1, column=0, sticky="ew", pady=8)
        for column in (1, 3):
            query.columnconfigure(column, weight=1)
        self._case_number = Field(query, 0, "Case number", width=24)
        self._keywords = Field(query, 1, "Keywords (comma separated, any)", width=24)
        self._correspondent = Field(query, 2, "From or to", width=24)
        right = ttk.Frame(query)
        right.grid(row=0, column=2, rowspan=3, sticky="nsew", padx=(16, 0))
        right.columnconfigure(1, weight=1)
        self._after = Field(right, 0, "After (YYYY-MM-DD)", width=14)
        self._before = Field(right, 1, "Before (YYYY-MM-DD)", width=14)
        self._max_results = Field(right, 2, "Max results (0 = default)", width=14)
        ttk.Button(query, text="Search", command=self._on_search).grid(row=3, column=0, columnspan=3, sticky="e", pady=(8, 0))

        messages = ttk.LabelFrame(self, text="3. Messages", padding=8)
        messages.grid(row=2, column=0, sticky="nsew")
        messages.columnconfigure(0, weight=1)
        messages.rowconfigure(0, weight=1)
        self._messages = Table(
            messages,
            (
                ("id", "Message", 90),
                ("sent", "Sent", 140),
                ("direction", "Dir", 60),
                ("from", "From", 160),
                ("to", "To", 160),
                ("subject", "Subject", 260),
                ("attachments", "Att", 40),
                ("imported", "Imported", 70),
            ),
            height=8,
            selectmode="extended",
            stretch=("subject",),
        )
        self._messages.grid(row=0, column=0, sticky="nsew")
        select = ttk.Frame(messages)
        select.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(select, text="Select all", command=self._messages.select_all).pack(side="left", padx=(0, 8))
        ttk.Button(select, text="Select new only", command=lambda: self._messages.select_where(lambda m: not m.imported)).pack(side="left")
        self._found = ttk.Label(messages, text="No search run yet.")
        self._found.grid(row=1, column=0, sticky="e", pady=(8, 0))

        importer = ttk.LabelFrame(self, text="4. Import", padding=8)
        importer.grid(row=3, column=0, sticky="ew", pady=8)
        importer.columnconfigure(1, weight=1)
        ttk.Label(importer, text="Destination folder").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._dest = ttk.Entry(importer)
        self._dest.grid(row=0, column=1, sticky="ew")
        ttk.Button(importer, text="Browse...", command=self._on_browse_dest).grid(row=0, column=2, padx=(8, 8))
        ttk.Button(importer, text="Import selected", command=self._on_import).grid(row=0, column=3)
        self._report = ttk.Label(importer, text="")
        self._report.grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))

        done = ttk.LabelFrame(self, text="Imported into this case", padding=8)
        done.grid(row=4, column=0, sticky="nsew")
        done.columnconfigure(0, weight=1)
        done.rowconfigure(0, weight=1)
        self._imported = Table(
            done,
            (
                ("id", "Message", 90),
                ("imported_at", "Imported", 140),
                ("direction", "Dir", 60),
                ("from", "From", 160),
                ("subject", "Subject", 260),
                ("files", "Files", 50),
            ),
            height=5,
            stretch=("subject",),
        )
        self._imported.grid(row=0, column=0, sticky="nsew")
        actions = ttk.Frame(done)
        actions.grid(row=1, column=0, sticky="e", pady=(8, 0))
        ttk.Button(actions, text="Forget missing files", command=self._on_prune).pack(side="left", padx=(0, 8))
        ttk.Button(actions, text="Refresh", command=self._refresh_imported).pack(side="left")

    def refresh(self) -> None:
        self._messages.fill((), lambda r: r)
        self._found.configure(text="No search run yet.")
        self._report.configure(text="")
        self._refresh_imported()
        self._restore_last_search()

    # --- handlers: one interface call each --------------------------------- #

    def _on_browse_credentials(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self.root, title="Choose the OAuth client file", filetypes=[("JSON", "*.json"), ("All files", "*.*")]
        )
        if chosen:
            self._credentials.delete(0, "end")
            self._credentials.insert(0, chosen)

    def _on_browse_dest(self) -> None:
        chosen = filedialog.askdirectory(parent=self.root, title="Choose the folder to import messages into")
        if chosen:
            self._dest.delete(0, "end")
            self._dest.insert(0, chosen)

    def _on_connect(self) -> None:
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return
        path = self._credentials.get().strip()
        if not path:
            self._status("Choose the OAuth client file first.")
            return
        try:
            account = self._mail.connect(session, path)
        except AppError as exc:
            self._fail(exc)
            return
        self._account.configure(text=f"Connected as {account.email} since {fmt_dt(account.connected_at)}.")
        self._status(f"Connected to {account.email}.")

    def _on_disconnect(self) -> None:
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return
        try:
            self._mail.disconnect(session)
        except AppError as exc:
            self._fail(exc)
            return
        self._account.configure(text="Not connected.")
        self._status("Disconnected from the mailbox.")

    def _on_search(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        try:
            query = MailQuery(
                case_number=self._case_number.get(),
                keywords=split_list(self._keywords.get()),
                correspondent=self._correspondent.get(),
                after=parse_date(self._after.get()),
                before=parse_date(self._before.get()),
                max_results=parse_int(self._max_results.get()),
            )
        except ValueError:
            self._status("Dates must be written YYYY-MM-DD and max results must be a whole number.")
            return
        if not (query.case_number or query.keywords or query.correspondent):
            self._status("Enter a case number, a keyword or a correspondent.")
            return
        try:
            rows = self._mail.search(session, case_id, query)
        except AppError as exc:
            self._fail(exc)
            return
        self._messages.fill(rows, self._format_summary)
        new = sum(1 for r in rows if not r.imported)
        self._found.configure(text=f"{len(rows)} message(s) found, {new} not yet imported.")
        self._status(f"Search found {len(rows)} message(s).")

    def _on_import(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        chosen = [m.message_id for m in self._messages.selected()]
        if not chosen:
            self._status("Select at least one message to import.")
            return
        dest = self._dest.get().strip()
        if not dest:
            self._status("Choose the destination folder first.")
            return
        try:
            report = self._mail.import_messages(session, case_id, chosen, dest, on_progress=self._progress(_PHASES))
        except AppError as exc:
            self._fail(exc)
            return
        failed = f"  Failed: {', '.join(report.failed)}" if report.failed else ""
        self._report.configure(
            text=f"Imported {report.imported}, skipped {report.skipped} already held, finished {fmt_dt(report.finished_at)}.{failed}"
        )
        self._status(f"Import complete: {report.imported} imported, {report.skipped} skipped, {len(report.failed)} failed.")
        self._refresh_imported()
        for row, summary in zip(self._messages.tree.get_children(), self._messages.items()):
            if summary.message_id in chosen and summary.message_id not in report.failed:
                self._messages.tree.set(row, "imported", "yes")

    def _on_prune(self) -> None:
        context = self._context()
        if context is None:
            return
        session, case_id = context
        try:
            forgotten = self._mail.prune_missing(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._refresh_imported()
        if forgotten:
            self._status(f"Forgot {forgotten} import(s) whose files are gone. Search again and import the new messages.")
        else:
            self._status("Every imported message still has its files.")

    def _restore_last_search(self) -> None:
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            last = self._mail.last_search(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        if last is None:
            return
        q = last.query
        self._case_number.set(q.case_number)
        self._keywords.set(", ".join(q.keywords))
        self._correspondent.set(q.correspondent)
        self._after.set(fmt_date(last.searched_at.date()))
        self._before.set(fmt_date(q.before))
        self._max_results.set(str(q.max_results) if q.max_results else "")

    def _refresh_imported(self) -> None:
        self._imported.fill((), lambda r: r)
        session, case_id = self._shell.session, self._shell.case_id
        if session is None or case_id is None:
            return
        try:
            rows = self._mail.imported(session, case_id)
        except AppError as exc:
            self._fail(exc)
            return
        self._imported.fill(rows, self._format_imported)

    # --- rendering ---------------------------------------------------------- #

    @staticmethod
    def _format_summary(m: MailSummary) -> tuple[str, ...]:
        return (
            m.message_id,
            fmt_dt(m.sent_at),
            m.direction.value,
            m.from_addr,
            m.to_addr,
            m.subject,
            str(m.attachment_count),
            "yes" if m.imported else "no",
        )

    @staticmethod
    def _format_imported(m: ImportedMessage) -> tuple[str, ...]:
        return (m.message_id, fmt_dt(m.imported_at), m.direction.value, m.from_addr, m.subject, str(len(m.files)))
