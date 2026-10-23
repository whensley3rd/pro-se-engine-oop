"""Freeze-safe paths and the setup checks."""
from __future__ import annotations

from app import paths, setup_check


def test_not_frozen_from_source():
    assert paths.is_frozen() is False
    assert (paths.resource_dir() / "app").is_dir()


def test_log_path_from_source_stays_in_the_repo():
    assert paths.log_path() == paths.resource_dir() / "debug.log"


def test_log_path_when_installed_is_per_user(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    p = paths.log_path()
    assert p.parent == tmp_path / paths.APP_DIR_NAME
    assert p.parent.is_dir()


def test_vendor_dirs_only_when_present(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "install_dir", lambda: tmp_path)
    assert paths.vendor_bin_dirs() == []
    (tmp_path / "vendor" / "tesseract").mkdir(parents=True)
    assert paths.vendor_bin_dirs() == [str(tmp_path / "vendor" / "tesseract")]


def test_run_checks_reports_each_requirement(temp_db, tmp_path, monkeypatch):
    monkeypatch.setattr(setup_check, "find_chrome", lambda: None)
    monkeypatch.setattr(setup_check, "cdp_reachable", lambda url, timeout=2.0: False)
    checks = {c.name: c for c in setup_check.run_checks(str(tmp_path / "docs"))}
    assert checks["Google Chrome"].ok is False and checks["Google Chrome"].required
    assert checks["Documents folder"].ok is True
    assert checks["Saved-data file"].ok is True
    assert checks["Chrome debug window"].required is False


def test_blank_documents_folder_is_flagged(temp_db, monkeypatch):
    monkeypatch.setattr(setup_check, "find_chrome", lambda: "C:/chrome.exe")
    monkeypatch.setattr(setup_check, "cdp_reachable", lambda url, timeout=2.0: True)
    names = [c.name for c in setup_check.run_checks("")]
    assert "Documents folder" not in names      # only checked once the user picked one


def test_diagnostics_text_tolerates_missing_log(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert "no log file yet" in setup_check.diagnostics_text()
