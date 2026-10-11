"""Contract tests for ``SetupChecker``.

Driven through the ``env`` controller the builder returns (see
``conftest.py``): a fake machine whose tools, browser, database and log the
tests install, remove and break. Only the documents-folder check touches
the real file system, through ``tmp_path``.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from contracts import (
    DEFAULT_DEBUG_BROWSER_URL,
    DEFAULT_LOG_TAIL_LINES,
    OPTIONAL_CHECKS,
    CheckId,
    CheckResult,
    CheckStatus,
    Diagnostics,
    SetupReport,
)


@pytest.fixture
def checker(diagnostics_services):
    checker, env = diagnostics_services
    return checker, env


def _by_id(report: SetupReport) -> dict[CheckId, CheckResult]:
    return {r.check: r for r in report.results}


# --------------------------------------------------------------------------- #
# Implementation-free
# --------------------------------------------------------------------------- #


def test_check_ids_and_optional_set():
    assert [c.value for c in CheckId] == ["chrome", "debug_browser", "tesseract", "ghostscript", "documents_folder", "database"]
    assert OPTIONAL_CHECKS == {CheckId.DEBUG_BROWSER, CheckId.TESSERACT, CheckId.GHOSTSCRIPT}
    assert DEFAULT_DEBUG_BROWSER_URL == "http://127.0.0.1:9222" and DEFAULT_LOG_TAIL_LINES == 200


def test_results_are_frozen_data_not_prose():
    r = CheckResult(CheckId.CHROME, CheckStatus.OK, required=True, location=r"C:\chrome.exe")
    assert r.ok and r.error == ""
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.status = CheckStatus.MISSING  # type: ignore[misc]
    assert {f.name for f in dataclasses.fields(CheckResult)} == {"check", "status", "required", "location", "error"}
    assert "detail" not in {f.name for f in dataclasses.fields(CheckResult)}, "no display text in the contract"


def test_report_ready_ignores_optional_checks():
    ok = CheckResult(CheckId.CHROME, CheckStatus.OK, True)
    optional_missing = CheckResult(CheckId.TESSERACT, CheckStatus.MISSING, False)
    required_missing = CheckResult(CheckId.DATABASE, CheckStatus.ERROR, True, error="disk I/O error")
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    assert SetupReport(now, (ok, optional_missing)).ready
    assert not SetupReport(now, (ok, optional_missing, required_missing)).ready


# --------------------------------------------------------------------------- #
# run_checks
# --------------------------------------------------------------------------- #


def test_report_has_every_check_in_order(checker):
    checker, _ = checker
    report = checker.run_checks()
    assert isinstance(report, SetupReport)
    assert report.checked_at.tzinfo is not None
    assert [r.check for r in report.results] == list(CheckId)
    for r in report.results:
        assert r.required == (r.check not in OPTIONAL_CHECKS)


def test_bare_machine_is_not_ready(checker):
    checker, env = checker
    for check in (CheckId.CHROME, CheckId.TESSERACT, CheckId.GHOSTSCRIPT):
        env.remove(check)
    env.browser_up = False
    report = checker.run_checks()
    by_id = _by_id(report)
    assert by_id[CheckId.CHROME].status is CheckStatus.MISSING
    assert by_id[CheckId.TESSERACT].status is CheckStatus.MISSING
    assert by_id[CheckId.GHOSTSCRIPT].status is CheckStatus.MISSING
    assert by_id[CheckId.DEBUG_BROWSER].status is CheckStatus.UNREACHABLE
    assert by_id[CheckId.DEBUG_BROWSER].location == DEFAULT_DEBUG_BROWSER_URL
    assert by_id[CheckId.DOCUMENTS_FOLDER].status is CheckStatus.NOT_CONFIGURED
    assert not report.ready


def test_installed_tools_report_their_location(checker):
    checker, env = checker
    env.install(CheckId.CHROME, r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    env.install(CheckId.TESSERACT, r"C:\Tools\tesseract.exe")
    env.install(CheckId.GHOSTSCRIPT, r"C:\Tools\gswin64c.exe")
    env.browser_up = True
    by_id = _by_id(checker.run_checks(debug_browser_url="http://127.0.0.1:9333"))
    assert by_id[CheckId.CHROME] == CheckResult(CheckId.CHROME, CheckStatus.OK, True, r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    assert by_id[CheckId.TESSERACT].ok and by_id[CheckId.TESSERACT].location == r"C:\Tools\tesseract.exe"
    assert by_id[CheckId.GHOSTSCRIPT].ok and by_id[CheckId.GHOSTSCRIPT].location == r"C:\Tools\gswin64c.exe"
    assert by_id[CheckId.DEBUG_BROWSER] == CheckResult(CheckId.DEBUG_BROWSER, CheckStatus.OK, False, "http://127.0.0.1:9333")


def test_documents_folder_is_really_probed(checker, tmp_path: Path):
    checker, _ = checker
    folder = tmp_path / "Documents" / "Legal"
    ok = _by_id(checker.run_checks(documents_folder=str(folder)))[CheckId.DOCUMENTS_FOLDER]
    assert ok.status is CheckStatus.OK and Path(ok.location) == folder
    assert folder.is_dir(), "a missing folder is created, not reported"
    assert list(folder.iterdir()) == [], "the probe file is removed"

    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")
    bad = _by_id(checker.run_checks(documents_folder=str(blocker)))[CheckId.DOCUMENTS_FOLDER]
    assert bad.status is CheckStatus.ERROR and bad.error and bad.required


def test_database_check_reports_the_store(checker):
    checker, env = checker
    db = _by_id(checker.run_checks())[CheckId.DATABASE]
    assert db.ok and db.location and db.required
    env.fail(CheckId.DATABASE, "database is locked")
    broken = _by_id(checker.run_checks())[CheckId.DATABASE]
    assert (broken.status, broken.error) == (CheckStatus.ERROR, "database is locked")


def test_ready_when_every_required_check_passes(checker, tmp_path: Path):
    checker, env = checker
    env.install(CheckId.CHROME, r"C:\chrome.exe")
    for check in (CheckId.TESSERACT, CheckId.GHOSTSCRIPT):
        env.remove(check)
    env.browser_up = False
    report = checker.run_checks(documents_folder=str(tmp_path))
    assert report.ready
    assert {r.check for r in report.results if not r.ok} == {CheckId.DEBUG_BROWSER, CheckId.TESSERACT, CheckId.GHOSTSCRIPT}


# --------------------------------------------------------------------------- #
# diagnostics
# --------------------------------------------------------------------------- #


def test_diagnostics_without_a_log(checker):
    checker, env = checker
    d = checker.diagnostics()
    assert isinstance(d, Diagnostics)
    assert d.generated_at.tzinfo is not None
    assert d.log_path == env.log_path and d.log_tail == () and d.log_error == ""
    assert isinstance(d.frozen_build, bool) and isinstance(d.app_version, str)


def test_diagnostics_returns_the_tail_verbatim(checker):
    checker, env = checker
    lines = [f"12:00:{i % 60:02d} INFO line {i}" for i in range(250)]
    for line in lines:
        env.append_log(line)
    d = checker.diagnostics()
    assert list(d.log_tail) == lines[-DEFAULT_LOG_TAIL_LINES:]
    short = checker.diagnostics(max_lines=10)
    assert list(short.log_tail) == lines[-10:]
    assert "hunter22" not in "\n".join(d.log_tail)


def test_unreadable_log_is_reported_not_raised(checker):
    checker, env = checker
    env.append_log("one line")
    env.break_log("Permission denied")
    d = checker.diagnostics()
    assert d.log_tail == () and d.log_error == "Permission denied"
