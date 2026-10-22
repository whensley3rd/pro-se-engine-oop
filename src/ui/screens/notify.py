"""SMTP settings and test delivery through the injected Notifier contract."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from contracts import AppError, NotificationSettings, Notifier

from src.ui.screens.base import Field, Screen, Shell, fmt_dt, parse_int, split_list


class NotifyScreen(Screen):
    title = "Notifications"

    def __init__(self, parent: tk.Misc, shell: Shell, notifier: Notifier) -> None:
        self._notifier = notifier
        super().__init__(parent, shell)

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        self._host = Field(self, 0, "SMTP host")
        self._port = Field(self, 1, "SMTP port")
        self._user = Field(self, 2, "SMTP user")
        self._password = Field(self, 3, "New password (blank keeps stored password)", show="*")
        self._recipients = Field(self, 4, "Recipients (comma-separated)")
        self._has_password = ttk.Label(self, text="")
        self._has_password.grid(row=5, column=1, sticky="w", pady=4)
        self._clear_password = tk.BooleanVar(value=False)
        ttk.Checkbutton(self, text="Clear stored password", variable=self._clear_password).grid(
            row=6, column=1, sticky="w"
        )
        actions = ttk.Frame(self)
        actions.grid(row=7, column=1, sticky="w", pady=8)
        for label, command in (
            ("Save settings", self._on_configure),
            ("Send test", self._on_send_test),
            ("Refresh", self.refresh),
        ):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(0, 8))
        ttk.Label(self, text="Save settings before sending a test. Settings apply to all cases.").grid(
            row=8, column=1, sticky="w"
        )

    def refresh(self) -> None:
        self._password.clear()
        self._clear_password.set(False)
        session = self._shell.session
        if session is None:
            return
        try:
            settings = self._notifier.settings(session)
        except AppError as exc:
            self._fail(exc)
            return
        self._render(settings)

    def _on_configure(self) -> None:
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return
        try:
            settings = NotificationSettings(
                smtp_host=self._host.get(),
                smtp_port=parse_int(self._port.get(), NotificationSettings().smtp_port),
                smtp_user=self._user.get(),
                recipients=split_list(self._recipients.get()),
            )
        except ValueError:
            self._status("SMTP port must be a whole number.")
            return
        try:
            settings = self._notifier.configure(
                session, settings,
                password="" if self._clear_password.get() else self._password.entry.get() or None,
            )
        except AppError as exc:
            self._fail(exc)
            return
        finally:
            self._password.clear()
        self._render(settings)
        self._status("Notification settings saved.")

    def _on_send_test(self) -> None:
        session = self._shell.session
        if session is None:
            self._status("Log in first.")
            return
        try:
            receipt = self._notifier.send_test(session)
        except AppError as exc:
            self._fail(exc)
            return
        self._status(f"Test notification sent to {', '.join(receipt.recipients)} at {fmt_dt(receipt.sent_at)}.")

    def _render(self, settings: NotificationSettings) -> None:
        self._host.set(settings.smtp_host)
        self._port.set(str(settings.smtp_port))
        self._user.set(settings.smtp_user)
        self._recipients.set(", ".join(settings.recipients))
        self._has_password.configure(text="Password stored." if settings.has_password else "No password stored.")
        self._clear_password.set(False)
