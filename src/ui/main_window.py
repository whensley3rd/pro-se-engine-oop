"""The main window: login, the shared case picker, the status bar and one
notebook tab per injected service.

Everything the user can do here ends in exactly one call on an injected
``contracts`` service. This module and the screens parse input and render
output; they never compute, store, or fetch anything themselves.

Docket search/download jobs use the injected DocketWorker and a Tk event
poller. Other feature handlers remain synchronous. Workers never call Tk.

Services with no production implementation yet may be passed as ``None``;
their tab is simply not shown.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import (
    AppError,
    CaseRegistry,
    Classifier,
    DocClassRegistry,
    DocFiling,
    CaseLedger,
    RuleLibrary,
    Vocabulary,
    Projector,
    AuditSampler,
    GroupReview,
    InventoryEditor,
    DocketScheduler,
    DocketSearcher,
    DocketWorker,
    FileIntake,
    FormsDownloader,
    MailImporter,
    Normalizer,
    Notifier,
    ProposalReview,
    Session,
    SessionExpiredError,
    SetupChecker,
    UserAuthenticator,
)

from src.ui.errors import describe_error
from contracts.rule_authoring import RuleAuthoring
from src.ui.screens import (
    ClassifyScreen,
    DocketScreen,
    FilingScreen,
    LedgerScreen,
    CatalogSetupScreen,
    ProjectionScreen,
    AuditScreen,
    GroupedScreen,
    RecatalogScreen,
    FormsScreen,
    IntakeScreen,
    MailScreen,
    NormalizeScreen,
    NotifyScreen,
    ReviewScreen,
    ScheduleScreen,
    Screen,
    SettingsScreen,
    SetupScreen,
)


class MainWindow:
    """Top-level application window.

    Args:
        authenticator: Any ``UserAuthenticator`` implementation.
        cases: Any ``CaseRegistry`` implementation.
        intake: Any ``FileIntake`` implementation.
        normalizer, classifier, review, docket, mail, scheduler, forms, setup, notifier:
            Optional services; a tab appears for each one supplied.
        title: Window title.
        session: Start signed in with this session instead of showing the
            login screen (``main.py --no-login``).
        rule_authoring: Optional click-to-rule editor for eligible classifier pauses.
        classes, filing: The filing-class table and class assignment; the
            Filing tab appears when both are supplied.
    """

    def __init__(
        self,
        authenticator: UserAuthenticator,
        cases: CaseRegistry,
        intake: FileIntake,
        normalizer: Normalizer | None = None,
        classifier: Classifier | None = None,
        review: ProposalReview | None = None,
        docket: DocketSearcher | None = None,
        mail: MailImporter | None = None,
        scheduler: DocketScheduler | None = None,
        forms: FormsDownloader | None = None,
        setup: SetupChecker | None = None,
        title: str = "Pro Se Engine",
        docket_worker: DocketWorker | None = None,
        session: Session | None = None,
        rule_authoring: RuleAuthoring | None = None,
        notifier: Notifier | None = None,
        classes: DocClassRegistry | None = None,
        filing: DocFiling | None = None,
        ledger: CaseLedger | None = None,
        vocabulary: Vocabulary | None = None,
        rules: RuleLibrary | None = None,
        projector: Projector | None = None,
        audit: AuditSampler | None = None,
        grouped: GroupReview | None = None,
        editor: InventoryEditor | None = None,
    ) -> None:
        self._auth = authenticator
        self._cases = cases
        self._intake = intake
        self._docket_worker = docket_worker
        self._rule_authoring = rule_authoring
        self._classes = classes
        self._filing = filing
        self._ledger = ledger
        self._vocabulary = vocabulary
        self._rule_library = rules
        self._projector = projector
        self._audit = audit
        self._grouped = grouped
        self._editor = editor
        self._closing = False
        self._services = {
            "normalizer": normalizer,
            "classifier": classifier,
            "review": review,
            "docket": docket,
            "mail": mail,
            "scheduler": scheduler,
            "forms": forms,
            "setup": setup,
            "notifier": notifier,
        }
        self._session: Session | None = None
        self._case_id: int | None = None
        self._case_ids: list[int] = []
        self._screens: list[Screen] = []
        self._selected_tab = ""

        self._root = tk.Tk()
        self._root.title(title)
        self._root.minsize(960, 640)
        self._root.protocol("WM_DELETE_WINDOW", self.destroy)

        self._status = tk.StringVar(value="Not logged in.")
        self._build_login_frame()
        self._build_main_frame()
        self._build_status_bar()
        if session is None:
            self._show_login()
        else:
            self._session = session
            self.set_status(f"Welcome, {session.user.username}.")
            self._show_main()

    # ------------------------------------------------------------------ #
    # Public API (what main.py calls)
    # ------------------------------------------------------------------ #

    def start(self) -> None:
        """Run the Tk event loop until the window closes."""
        self._root.mainloop()

    def destroy(self) -> None:
        """Tear the window down without running the loop (used by tests)."""
        self._closing = True
        if self._docket_worker:
            self._docket_worker.close()
        if self._docket_screen and self._docket_screen.busy:
            self.set_status("Stopping docket work; preserving completed downloads...")
            self._root.after(100, self.destroy)
            return
        self._root.destroy()

    def docket_busy(self) -> bool:
        return bool(self._docket_screen and self._docket_screen.busy)

    def schedule_busy(self) -> bool:
        return bool(self._schedule_screen and self._schedule_screen._running)

    # ------------------------------------------------------------------ #
    # Shell protocol (what the screens may ask of the window)
    # ------------------------------------------------------------------ #

    @property
    def root(self) -> tk.Tk:
        return self._root

    @property
    def session(self) -> Session | None:
        return self._session

    @property
    def case_id(self) -> int | None:
        return self._case_id

    @property
    def case_ids(self) -> list[int]:
        return list(self._case_ids)

    def set_status(self, text: str) -> None:
        self._status.set(text)

    def fail(self, exc: BaseException) -> None:
        """Every error path funnels through here so messaging stays in one place."""
        self.set_status(describe_error(exc))
        if isinstance(exc, SessionExpiredError):
            self._session = None
            self._case_id = None
            self._show_login()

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
        f.rowconfigure(2, weight=1)

        header = ttk.Frame(f)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self._whoami = ttk.Label(header, text="")
        self._whoami.grid(row=0, column=0, sticky="w")
        ttk.Button(header, text="Logout", command=self._on_logout).grid(row=0, column=1, sticky="e")

        # The case picker is shared by every tab.
        case_row = ttk.Frame(f)
        case_row.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        case_row.columnconfigure(1, weight=1)
        case_row.columnconfigure(3, weight=1)
        self._scope_label = ttk.Label(case_row, text="Case")
        self._scope_label.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._case_box = ttk.Combobox(case_row, state="readonly")
        self._case_box.grid(row=0, column=1, sticky="ew")
        self._case_box.bind("<<ComboboxSelected>>", lambda _e: self._on_case_selected())
        ttk.Button(case_row, text="Refresh", command=self._refresh_cases).grid(row=0, column=2, padx=(8, 16))
        self._new_case = ttk.Entry(case_row)
        self._new_case.grid(row=0, column=3, sticky="ew")
        self._new_case_button = ttk.Button(case_row, text="New case", command=self._on_create_context)
        self._new_case_button.grid(row=0, column=4, padx=(8, 0))
        self._new_case.bind("<Return>", lambda _e: self._on_create_context())

        self._tabs = ttk.Notebook(f)
        self._tabs.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        # A tab re-reads its data when selected, so work done on one tab
        # (classifying) shows up on the next (reviewing) without a manual refresh.
        self._tabs.bind("<<NotebookTabChanged>>", lambda _e: self._refresh_selected_screen())

        self._intake_screen = self._add_screen(IntakeScreen(self._tabs, self, self._intake))
        self._normalize_screen = self._optional(NormalizeScreen, "normalizer")
        self._classify_screen = self._optional(ClassifyScreen, "classifier")
        self._review_screen = self._optional(ReviewScreen, "review")
        self._filing_screen = None
        if self._filing is not None and self._classes is not None:
            self._filing_screen = self._add_screen(FilingScreen(self._tabs, self, self._filing, self._classes))
        self._grouped_screen = None
        if self._grouped is not None:
            self._grouped_screen = self._add_screen(GroupedScreen(self._tabs, self, self._grouped))
        self._catalog_setup_screen = None
        if self._vocabulary is not None and self._rule_library is not None:
            self._catalog_setup_screen = self._add_screen(
                CatalogSetupScreen(self._tabs, self, self._vocabulary, self._rule_library)
            )
        self._ledger_screen = None
        if self._ledger is not None:
            self._ledger_screen = self._add_screen(LedgerScreen(self._tabs, self, self._ledger))
        self._recatalog_screen = None
        if self._editor is not None:
            self._recatalog_screen = self._add_screen(RecatalogScreen(self._tabs, self, self._editor))
        self._audit_screen = None
        if self._audit is not None:
            self._audit_screen = self._add_screen(AuditScreen(self._tabs, self, self._audit))
        self._projector_screen = None
        if self._projector is not None:
            self._projector_screen = self._add_screen(ProjectionScreen(self._tabs, self, self._projector))
        self._docket_screen = self._optional(DocketScreen, "docket")
        self._mail_screen = self._optional(MailScreen, "mail")
        self._schedule_screen = self._optional(ScheduleScreen, "scheduler")
        self._forms_screen = self._optional(FormsScreen, "forms")
        self._setup_screen = self._optional(SetupScreen, "setup")
        self._notify_screen = self._optional(NotifyScreen, "notifier")
        self._settings_screen = self._add_screen(SettingsScreen(self._tabs, self, self._cases))

    def _optional(self, screen_type: type, key: str) -> Screen | None:
        service = self._services[key]
        if service is not None and key == "docket":
            return self._add_screen(screen_type(self._tabs, self, service, worker=self._docket_worker))
        if service is not None and key == "classifier":
            return self._add_screen(screen_type(self._tabs, self, service, rule_authoring=self._rule_authoring))
        return None if service is None else self._add_screen(screen_type(self._tabs, self, service))

    def _add_screen(self, screen: Screen) -> Screen:
        self._tabs.add(screen, text=screen.title)
        self._screens.append(screen)
        return screen

    def _build_status_bar(self) -> None:
        bar = ttk.Label(self._root, textvariable=self._status, anchor="w", justify="left", relief="sunken", padding=(8, 4))
        bar.bind("<Configure>", lambda event: bar.configure(wraplength=max(240, event.width - 24)))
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
        self._refresh_cases()

    def _refresh_screens(self) -> None:
        for screen in self._screens:
            screen.refresh()

    def _refresh_selected_screen(self) -> None:
        selected = self._tabs.select()
        docket = getattr(self, "_docket_screen", None)
        named = docket is not None and selected == str(docket)
        self._scope_label.configure(text="Workspace" if named else "Case")
        self._new_case_button.configure(text="New workspace" if named else "New case")
        if self._session is None or selected == self._selected_tab:
            return  # Tk reports one switch more than once; refresh once per switch
        self._selected_tab = selected
        for screen in self._screens:
            if str(screen) == selected:
                screen.refresh()

    # ------------------------------------------------------------------ #
    # Event handlers: parse -> one interface call -> render
    # ------------------------------------------------------------------ #

    def _credentials(self) -> tuple[str, str]:
        return self._username.get().strip(), self._password.get()

    def _on_login(self) -> None:
        username, password = self._credentials()
        if not username or not password:
            self.set_status("Enter a username and password.")
            return
        try:
            self._session = self._auth.login(username, password)
        except AppError as exc:
            self.fail(exc)
            return
        self.set_status(f"Welcome, {self._session.user.username}.")
        self._show_main()

    def _on_register(self) -> None:
        username, password = self._credentials()
        if not username or not password:
            self.set_status("Enter a username and password.")
            return
        try:
            user = self._auth.register(username, password)
        except AppError as exc:
            self.fail(exc)
            return
        self.set_status(f"Account {user.username!r} created. You can log in now.")

    def _on_logout(self) -> None:
        if self.docket_busy():
            self._docket_screen.cancel()
            self.set_status("Stopping docket work before logout...")
            self._root.after(100, self._on_logout)
            return
        if self._session is not None:
            self._auth.logout(self._session)  # idempotent by contract
        self._session = None
        self._case_id = None
        self.set_status("Logged out.")
        self._show_login()

    # --- cases ---------------------------------------------------------- #

    def _refresh_cases(self) -> None:
        if self._session is None:
            return
        try:
            rows = self._cases.cases(self._session)
        except AppError as exc:
            self.fail(exc)
            return
        self._case_ids = [c.id for c in rows]
        self._case_box.configure(values=[c.display_name for c in rows])
        if self._case_id in self._case_ids:
            self._case_box.current(self._case_ids.index(self._case_id))
        elif rows:
            self._case_id = rows[-1].id
            self._case_box.current(len(rows) - 1)
        else:
            self._case_id = None
            self._case_box.set("")
        self._refresh_screens()

    def _on_case_selected(self) -> None:
        index = self._case_box.current()
        self._case_id = self._case_ids[index] if 0 <= index < len(self._case_ids) else None
        self._refresh_screens()

    def _on_new_case(self) -> None:
        if self._session is None:
            self._show_login()
            return
        text = self._new_case.get().strip()
        if not text:
            self.set_status("Enter a case number, e.g. 20-CVD-6144.")
            return
        try:
            case = self._cases.create_case(self._session, text)
        except AppError as exc:
            self.fail(exc)
            return
        self._new_case.delete(0, "end")
        self._case_id = case.id
        self.set_status(f"Case {case.case_number} created.")
        self._refresh_cases()

    def _on_create_context(self) -> None:
        if self._docket_screen is not None and self._tabs.select() == str(self._docket_screen):
            self._on_new_workspace()
        else:
            self._on_new_case()

    def _on_new_workspace(self) -> None:
        if self._session is None:
            self._show_login()
            return
        name = self._new_case.get().strip()
        if not name:
            self.set_status("Enter a workspace name, such as Bannon. No case number is needed.")
            return
        try:
            workspace = self._cases.create_workspace(self._session, name)
        except AppError as exc:
            self.fail(exc)
            return
        self._new_case.delete(0, "end")
        self._case_id = workspace.id
        self.set_status(f"Workspace {workspace.display_name} created. Save an attorney search using the bar number.")
        self._refresh_cases()
