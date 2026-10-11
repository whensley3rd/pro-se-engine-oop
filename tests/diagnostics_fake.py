"""Fake machine for the diagnostics contract tests.

One object plays both roles the ``DIAGNOSTICS_IMPLEMENTATIONS`` builder
needs: the private ``_Environment`` the production checker probes, and the
controller the tests drive (``install`` / ``remove`` / ``fail`` /
``browser_up`` / ``log_path`` / ``append_log`` / ``break_log``). A fresh
machine has the database and nothing else, and no log yet.
"""

from __future__ import annotations

from contracts import CheckId, CheckStatus
from src.features.diagnostics import _Environment

_LOCATED_BY_ENV = (CheckId.CHROME, CheckId.TESSERACT, CheckId.GHOSTSCRIPT, CheckId.DATABASE)


class FakeEnv(_Environment):
    def __init__(self, log_path: str, database_path: str) -> None:
        self._log_path = log_path
        self.browser_up = False
        self._found: dict[CheckId, tuple[CheckStatus, str, str]] = {
            check: (CheckStatus.MISSING, "", "") for check in _LOCATED_BY_ENV
        }
        self._found[CheckId.DATABASE] = (CheckStatus.OK, database_path, "")
        self._log: list[str] | None = None
        self._log_error = ""

    # -- controller (what the tests drive) ------------------------------------ #

    def install(self, check_id: CheckId, location: str) -> None:
        self._found[check_id] = (CheckStatus.OK, location, "")

    def remove(self, check_id: CheckId) -> None:
        self._found[check_id] = (CheckStatus.MISSING, "", "")

    def fail(self, check_id: CheckId, error: str) -> None:
        _, location, _ = self._found[check_id]
        self._found[check_id] = (CheckStatus.ERROR, location, error)

    def append_log(self, line: str) -> None:
        if self._log is None:
            self._log = []
        self._log.append(line)

    def break_log(self, error: str) -> None:
        self._log_error = error

    # -- _Environment (what the checker probes) ------------------------------- #

    @property
    def log_path(self) -> str:
        return self._log_path

    @property
    def database_path(self) -> str:
        return self._found[CheckId.DATABASE][1]

    def locate(self, check: CheckId) -> str | None:
        status, location, error = self._found[check]
        if status is CheckStatus.ERROR:
            raise OSError(error)
        return location if status is CheckStatus.OK else None

    def browser_answers(self, url: str, timeout: float) -> bool:
        return self.browser_up

    def open_database(self) -> None:
        status, _, error = self._found[CheckId.DATABASE]
        if status is not CheckStatus.OK:
            raise OSError(error or "unable to open database file")

    def read_log(self) -> str | None:
        if self._log_error:
            raise OSError(self._log_error)
        if self._log is None:
            return None
        return "".join(f"{line}\n" for line in self._log)
