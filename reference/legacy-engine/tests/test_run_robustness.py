"""Issue #17: interrupted runs never stay 'running'; a closed tab gets a clear message."""
from __future__ import annotations

from app import db
from app.models import RunRecord, SavedSearch
from app.scraper import BROWSER_CLOSED_MSG, is_browser_closed_error


def test_mark_stale_runs_only_touches_running_rows(temp_db):
    sid = db.upsert_search(SavedSearch(id=None, mode="party", label="t", params={}))
    done = db.create_run(RunRecord(id=None, search_id=sid, status="complete"))
    live = db.create_run(RunRecord(id=None, search_id=sid))      # default 'running'
    assert db.mark_stale_runs() == 1
    runs = {r.id: r for r in db.get_runs(sid)}
    assert runs[live].status == "error"
    assert runs[live].error_msg == db.STALE_RUN_MSG
    assert runs[live].finished_at
    assert runs[done].status == "complete"
    assert db.mark_stale_runs() == 0          # idempotent


def test_closed_browser_error_detection():
    assert is_browser_closed_error(
        Exception("Target page, context or browser has been closed"))
    assert not is_browser_closed_error(Exception("Timeout 30000ms exceeded"))
    assert "Chrome" in BROWSER_CLOSED_MSG
