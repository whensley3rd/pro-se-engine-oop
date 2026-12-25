"""Machine probes behind ``contracts.SetupChecker``.

Ported from ``pro-se-litigation-engine/app/setup_check.py`` and the
``find_chrome`` / ``cdp_reachable`` helpers in ``app/scraper.py``. The
legacy module answered with sentences; this one answers with the contract's
machine data (check id, status, where the thing was found, raw error text)
and leaves wording to the UI.

Every probe that depends on the machine (which tools are installed, whether
a browser answers, whether the database opens, what the log says) goes
through a private environment object so the contract tests can wire the
checker to a fake machine. The documents-folder check is the one exception:
it *is* a file-system probe, so it hits the real file system everywhere.

``run_checks`` and ``diagnostics`` never raise. A probe that fails is a
``CheckResult`` with ``ERROR`` (or a ``log_error``), never an exception.
"""

from __future__ import annotations

import http.client
import importlib.metadata
import os
import secrets
import shutil
import sqlite3
import sys
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path

from contracts import (
    DEFAULT_DEBUG_BROWSER_URL,
    DEFAULT_LOG_TAIL_LINES,
    OPTIONAL_CHECKS,
    CheckId,
    CheckResult,
    CheckStatus,
    Diagnostics,
    SetupChecker,
    SetupReport,
)

#: Distribution whose metadata supplies ``Diagnostics.app_version``.
DEFAULT_DISTRIBUTION = "pro-se-engine-oop"

#: Reported when the package metadata is not installed (a source checkout).
_UNKNOWN_VERSION = "0.0.0+unknown"

#: How long the debug-browser GET waits before reporting ``UNREACHABLE``.
_DEFAULT_BROWSER_TIMEOUT_SECONDS = 2.0

#: Where Chrome installs itself on Windows, in the order the original tried
#: them. ``%LOCALAPPDATA%`` is resolved at probe time, never at import.
_CHROME_SYSTEM_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
_CHROME_COMMAND_NAMES = ("chrome", "google-chrome")

#: Executable names ``shutil.which`` is asked for, per tool, in order.
_TOOL_COMMAND_NAMES: dict[CheckId, tuple[str, ...]] = {
    CheckId.TESSERACT: ("tesseract",),
    CheckId.GHOSTSCRIPT: ("gswin64c", "gs"),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# The machine
# --------------------------------------------------------------------------- #


class _Environment(ABC):
    """What the checker asks the machine. Implemented for real below and by
    a fake in the test suite.

    Any ``locate`` / ``open_database`` / ``read_log`` call may raise
    ``OSError`` or ``sqlite3.Error``; the checker turns that into an
    ``ERROR`` result (or ``log_error``) carrying the raw text.
    """

    @property
    @abstractmethod
    def log_path(self) -> str:
        """Where the application log lives, whether or not it exists yet."""

    @property
    @abstractmethod
    def database_path(self) -> str:
        """Where the saved-data file lives, whether or not it opens."""

    @abstractmethod
    def locate(self, check: CheckId) -> str | None:
        """Path of an installed tool (``CHROME`` / ``TESSERACT`` /
        ``GHOSTSCRIPT``), or ``None`` when it is not on this machine."""

    @abstractmethod
    def browser_answers(self, url: str, timeout: float) -> bool:
        """Whether something answers at the debug browser URL."""

    @abstractmethod
    def open_database(self) -> None:
        """Open the saved-data file read-only; raise when it will not open."""

    @abstractmethod
    def read_log(self) -> str | None:
        """The log's text, ``None`` when there is no log yet; raise when
        it exists but cannot be read."""


class _RealEnvironment(_Environment):
    """The actual machine: ``shutil.which``, the Chrome install paths, an
    HTTP GET to ``<url>/json/version``, a read-only SQLite open and a plain
    file read."""

    def __init__(self, db_path: str | Path, log_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._log_path = Path(log_path)

    @property
    def log_path(self) -> str:
        return str(self._log_path)

    @property
    def database_path(self) -> str:
        return str(self._db_path)

    def locate(self, check: CheckId) -> str | None:
        if check is CheckId.CHROME:
            return self._find_chrome()
        names = _TOOL_COMMAND_NAMES.get(check, ())
        for name in names:
            found = shutil.which(name)
            if found:
                return found
        return None

    @staticmethod
    def _find_chrome() -> str | None:
        """Path to chrome.exe, or ``None``: the system install folders, the
        per-user install under ``%LOCALAPPDATA%``, then whatever is on PATH."""
        local = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            *_CHROME_SYSTEM_PATHS,
            os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else "",
            *(shutil.which(name) or "" for name in _CHROME_COMMAND_NAMES),
        ]
        return next((c for c in candidates if c and os.path.exists(c)), None)

    def browser_answers(self, url: str, timeout: float) -> bool:
        try:
            with urllib.request.urlopen(f"{url.rstrip('/')}/json/version", timeout=timeout):
                return True
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            # URLError covers refused connections and bad hosts; HTTPException
            # covers a non-HTTP listener on the port (BadStatusLine); ValueError
            # covers an unparseable URL.
            return False

    def open_database(self) -> None:
        # ``mode=ro`` so a diagnostic never creates or alters the store. The
        # connect itself is lazy, so one statement forces sqlite to actually
        # read the header and reject a file that is not a database.
        uri = f"{self._db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        try:
            conn.execute("PRAGMA schema_version").fetchone()
        finally:
            conn.close()

    def read_log(self) -> str | None:
        if not self._log_path.exists():
            return None
        # ``errors="replace"`` as in the original: one bad byte must not turn
        # the whole log into a read failure.
        return self._log_path.read_text(encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# The checker
# --------------------------------------------------------------------------- #


class ProductionSetupChecker(SetupChecker):
    """Probes the machine through an environment object and reports.

    ``db_path`` is the saved-data file the other production services share
    and ``log_path`` the application log ``main.py`` writes. ``env`` lets a
    test wire the checker to a fake machine; left ``None``, the real one is
    probed and the two paths describe it. ``distribution`` names the
    installed package whose metadata gives ``app_version``.
    """

    def __init__(
        self,
        db_path: str | Path,
        log_path: str | Path,
        *,
        env: _Environment | None = None,
        distribution: str = DEFAULT_DISTRIBUTION,
        browser_timeout: float = _DEFAULT_BROWSER_TIMEOUT_SECONDS,
    ) -> None:
        self._env = env if env is not None else _RealEnvironment(db_path, log_path)
        self._distribution = distribution
        self._browser_timeout = browser_timeout

    # -- SetupChecker ---------------------------------------------------------- #

    def run_checks(
        self,
        documents_folder: str = "",
        debug_browser_url: str = DEFAULT_DEBUG_BROWSER_URL,
    ) -> SetupReport:
        results = []
        for check in CheckId:
            required = check not in OPTIONAL_CHECKS
            if check is CheckId.DEBUG_BROWSER:
                results.append(self._check_browser(debug_browser_url, required))
            elif check is CheckId.DOCUMENTS_FOLDER:
                results.append(_probe_folder(documents_folder, required))
            elif check is CheckId.DATABASE:
                results.append(self._check_database(required))
            else:
                results.append(self._check_tool(check, required))
        return SetupReport(_now(), tuple(results))

    def diagnostics(self, max_lines: int = DEFAULT_LOG_TAIL_LINES) -> Diagnostics:
        try:
            text = self._env.read_log()
            error = ""
        except (OSError, ValueError) as exc:
            text, error = None, str(exc)
        lines = text.splitlines() if text is not None else []
        tail = tuple(lines[-max_lines:]) if max_lines > 0 else ()
        return Diagnostics(
            generated_at=_now(),
            app_version=self._app_version(),
            frozen_build=bool(getattr(sys, "frozen", False)),
            log_path=self._env.log_path,
            log_tail=tail,
            log_error=error,
        )

    # -- probes ------------------------------------------------------------------ #

    def _check_tool(self, check: CheckId, required: bool) -> CheckResult:
        try:
            found = self._env.locate(check)
        except OSError as exc:
            return CheckResult(check, CheckStatus.ERROR, required, error=str(exc))
        if not found:
            return CheckResult(check, CheckStatus.MISSING, required)
        return CheckResult(check, CheckStatus.OK, required, found)

    def _check_browser(self, url: str, required: bool) -> CheckResult:
        up = self._env.browser_answers(url, self._browser_timeout)
        status = CheckStatus.OK if up else CheckStatus.UNREACHABLE
        return CheckResult(CheckId.DEBUG_BROWSER, status, required, url)

    def _check_database(self, required: bool) -> CheckResult:
        path = self._env.database_path
        try:
            self._env.open_database()
        except (sqlite3.Error, OSError, ValueError) as exc:
            return CheckResult(CheckId.DATABASE, CheckStatus.ERROR, required, path, str(exc))
        return CheckResult(CheckId.DATABASE, CheckStatus.OK, required, path)

    def _app_version(self) -> str:
        try:
            return importlib.metadata.version(self._distribution)
        except importlib.metadata.PackageNotFoundError:
            return _UNKNOWN_VERSION


def _probe_folder(documents_folder: str, required: bool) -> CheckResult:
    """``NOT_CONFIGURED`` when no folder is chosen; else create it if missing,
    write and remove a probe file, and report ``OK`` or the ``OSError``."""
    if not documents_folder.strip():
        return CheckResult(CheckId.DOCUMENTS_FOLDER, CheckStatus.NOT_CONFIGURED, required)
    folder = Path(documents_folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".write-probe-{secrets.token_hex(4)}"
        probe.write_bytes(b"")
        probe.unlink()
    except (OSError, ValueError) as exc:
        # FileExistsError when the path is a file; ValueError for a null byte.
        return CheckResult(CheckId.DOCUMENTS_FOLDER, CheckStatus.ERROR, required, str(folder), str(exc))
    return CheckResult(CheckId.DOCUMENTS_FOLDER, CheckStatus.OK, required, str(folder))
