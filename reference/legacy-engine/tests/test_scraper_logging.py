"""Issue #15: scraper messages reach the logger (debug.log), not just the GUI pane."""
from __future__ import annotations

import logging

from app.models import Settings
from app.scraper import RUN_LOGGER_NAME, Scraper


def test_log_goes_to_callback_and_logger(caplog):
    seen = []
    scraper = Scraper(Settings(), log_cb=seen.append)
    with caplog.at_level(logging.INFO, logger=RUN_LOGGER_NAME):
        scraper._log("hello from the scraper")
    assert seen == ["hello from the scraper"]
    assert "hello from the scraper" in caplog.text


def test_log_without_callback_still_reaches_logger(caplog):
    scraper = Scraper(Settings())
    with caplog.at_level(logging.INFO, logger=RUN_LOGGER_NAME):
        scraper._log("no gui attached")
    assert "no gui attached" in caplog.text


class _FakePage:
    def __init__(self, messages, shot_ok=True):
        self._messages, self._shot_ok, self.shots = messages, shot_ok, []

    def evaluate(self, _script):
        return self._messages

    def screenshot(self, path):
        if not self._shot_ok:
            raise RuntimeError("no page")
        self.shots.append(path)


def test_empty_results_logs_portal_message_and_screenshot(tmp_path, monkeypatch):
    from app import paths
    monkeypatch.setattr(paths, "app_data_dir", lambda: tmp_path)
    seen = []
    page = _FakePage(["Please enter a last name.", "Please enter a first name."])
    Scraper(Settings(), log_cb=seen.append)._report_empty_results(page)
    assert any("Portal rejected the search: Please enter a last name. | "
               "Please enter a first name." in m for m in seen)
    assert len(page.shots) == 1 and page.shots[0].startswith(str(tmp_path))


def test_empty_results_without_message_says_so(tmp_path, monkeypatch):
    from app import paths
    monkeypatch.setattr(paths, "app_data_dir", lambda: tmp_path)
    seen = []
    Scraper(Settings(), log_cb=seen.append)._report_empty_results(_FakePage([], shot_ok=False))
    assert any("No validation message found" in m for m in seen)
    assert any("Could not save screenshot" in m for m in seen)


def test_clear_form_fields_targets_every_managed_field():
    class _Page:
        def __init__(self): self.calls = []
        def evaluate(self, script, arg=None):
            self.calls.append(arg)
            return 3
    seen, page = [], _Page()
    Scraper(Settings(), log_cb=seen.append)._clear_form_fields(page)
    text_ids, combo_ids = page.calls[0]
    for needed in ("caseCriteria_SearchCriteria", "caseCriteria_NameLast", "caseCriteria_NameFirst",
                   "caseCriteria.FileDateStart", "caseCriteria.FileDateEnd",
                   "caseCriteria.DOBFrom", "caseCriteria.DOBTo"):
        assert needed in text_ids
    assert set(combo_ids) == {"caseCriteria_CaseType", "caseCriteria_CaseStatus"}
    assert any("Cleared 3" in m for m in seen)
