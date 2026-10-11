"""Production-only tests for the real machine probes behind
``ProductionSetupChecker``: the ported ``find_chrome`` candidate list, the
``shutil.which`` fallbacks, the read-only SQLite open and the log read.

The contract tests drive the checker through a fake environment, so this is
the only place the ported probe logic itself is exercised. ``which`` and
``os.path.exists`` are monkeypatched so the result does not depend on what
is installed on the machine running the suite.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from contracts import CheckId, CheckStatus
from src.features.diagnostics import ProductionSetupChecker, _RealEnvironment

CHROME_SYSTEM = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


@pytest.fixture
def env(tmp_path: Path) -> _RealEnvironment:
    return _RealEnvironment(tmp_path / "app.db", tmp_path / "debug.log")


def _fake_machine(monkeypatch: pytest.MonkeyPatch, *, on_path: dict[str, str], on_disk: set[str]) -> None:
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: on_path.get(name))
    monkeypatch.setattr(os.path, "exists", lambda p: p in on_disk)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\someone\AppData\Local")


# --------------------------------------------------------------------------- #
# tools
# --------------------------------------------------------------------------- #


def test_chrome_prefers_the_system_install(env, monkeypatch):
    per_user = os.path.join(r"C:\Users\someone\AppData\Local", "Google", "Chrome", "Application", "chrome.exe")
    _fake_machine(monkeypatch, on_path={"chrome": r"C:\on\path\chrome.exe"}, on_disk={CHROME_SYSTEM, per_user})
    assert env.locate(CheckId.CHROME) == CHROME_SYSTEM


def test_chrome_falls_back_to_per_user_install_then_path(env, monkeypatch):
    per_user = os.path.join(r"C:\Users\someone\AppData\Local", "Google", "Chrome", "Application", "chrome.exe")
    _fake_machine(monkeypatch, on_path={"chrome": r"C:\on\path\chrome.exe"}, on_disk={per_user})
    assert env.locate(CheckId.CHROME) == per_user

    _fake_machine(monkeypatch, on_path={"google-chrome": "/usr/bin/google-chrome"}, on_disk={"/usr/bin/google-chrome"})
    assert env.locate(CheckId.CHROME) == "/usr/bin/google-chrome"


def test_chrome_on_path_must_still_exist(env, monkeypatch):
    _fake_machine(monkeypatch, on_path={"chrome": r"C:\stale\chrome.exe"}, on_disk=set())
    assert env.locate(CheckId.CHROME) is None


def test_ghostscript_tries_gswin64c_then_gs(env, monkeypatch):
    _fake_machine(monkeypatch, on_path={"gs": "/usr/bin/gs"}, on_disk=set())
    assert env.locate(CheckId.GHOSTSCRIPT) == "/usr/bin/gs"
    _fake_machine(monkeypatch, on_path={"gs": "/usr/bin/gs", "gswin64c": r"C:\gs\gswin64c.exe"}, on_disk=set())
    assert env.locate(CheckId.GHOSTSCRIPT) == r"C:\gs\gswin64c.exe"
    _fake_machine(monkeypatch, on_path={"tesseract": r"C:\t\tesseract.exe"}, on_disk=set())
    assert env.locate(CheckId.TESSERACT) == r"C:\t\tesseract.exe"
    assert env.locate(CheckId.GHOSTSCRIPT) is None


# --------------------------------------------------------------------------- #
# database and log, through the checker
# --------------------------------------------------------------------------- #


def _result(checker: ProductionSetupChecker, check: CheckId):
    return {r.check: r for r in checker.run_checks().results}[check]


def test_database_opens_read_only_and_reports_its_path(tmp_path: Path):
    db = tmp_path / "ProSe Engine" / "app.db"  # a space, like the default data folder
    db.parent.mkdir()
    sqlite3.connect(db).execute("CREATE TABLE t (x)").connection.close()
    checker = ProductionSetupChecker(db, tmp_path / "debug.log")
    result = _result(checker, CheckId.DATABASE)
    assert result.status is CheckStatus.OK and result.location == str(db)


def test_missing_or_corrupt_database_is_an_error_not_an_exception(tmp_path: Path):
    missing = ProductionSetupChecker(tmp_path / "nope.db", tmp_path / "debug.log")
    result = _result(missing, CheckId.DATABASE)
    assert result.status is CheckStatus.ERROR and result.error and result.location == str(tmp_path / "nope.db")
    assert not (tmp_path / "nope.db").exists(), "a read-only open never creates the store"

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_text("this is not a database")
    result = _result(ProductionSetupChecker(corrupt, tmp_path / "debug.log"), CheckId.DATABASE)
    assert result.status is CheckStatus.ERROR and "not a database" in result.error and result.location == str(corrupt)


def test_database_created_by_the_authenticator_opens_read_only(tmp_path: Path):
    """The real store is made by ProductionAuthenticator; the read-only probe
    must work while that connection is alive and after it is gone."""
    from src.features import ProductionAuthenticator

    db = tmp_path / "app.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1_000)
    checker = ProductionSetupChecker(db, tmp_path / "debug.log")
    live = _result(checker, CheckId.DATABASE)
    assert live.status is CheckStatus.OK and live.location == str(db)
    del auth
    assert _result(checker, CheckId.DATABASE).status is CheckStatus.OK


def test_log_tail_is_read_from_disk_verbatim(tmp_path: Path):
    log = tmp_path / "debug.log"
    checker = ProductionSetupChecker(tmp_path / "app.db", log)
    assert checker.diagnostics().log_tail == ()
    log.write_bytes(b"first\nsecond \xff bad byte\nthird\n")
    d = checker.diagnostics(max_lines=2)
    assert d.log_path == str(log) and d.log_error == ""
    assert d.log_tail == ("second \ufffd bad byte", "third")
    assert isinstance(d.frozen_build, bool) and d.app_version
