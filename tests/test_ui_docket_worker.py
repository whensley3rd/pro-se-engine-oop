"""Existing worker integration: Tk keeps processing events while a job is active."""
import time
from contextlib import nullcontext
from threading import Event, get_ident
from unittest.mock import Mock

import pytest

from contracts import DocketWorker, IncompleteCollectionError
from src.features.docket_worker import BackgroundDocketWorker
from src.testing.mocks import _simple_pdf
from tests.test_ui import harness, _login, _new_case


def pump(window, predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        window.root.update()
        time.sleep(.005)
    assert predicate()


@pytest.mark.parametrize("partial", [False, True])
def test_worker_downloads_return_immediately_gui_heartbeat_and_filing_summary(harness, monkeypatch, partial):
    win = harness.window
    _login(win); _new_case(win)
    screen = win._docket_screen
    harness.portal.publish("20CVD006144-590")
    harness.portal.publish_document("20CVD006144-590", "d1", "Complaint.pdf", _simple_pdf(["Complaint"]))
    if partial:
        harness.portal.discovery_failures.add("20CVD006144-590")
    screen._label.set("attorney"); screen._bar_number.set("12345"); screen._on_save()
    screen._dest.insert(0, str(harness.tmp))
    entered, release = Event(), Event()
    original = screen._docket.print_dockets
    owner = get_ident()
    def held(*args, **kwargs):
        assert get_ident() != owner
        entered.set()
        while not release.wait(.005) and not kwargs["stop"]():
            pass
        return original(*args, **kwargs)
    monkeypatch.setattr(screen._docket, "print_dockets", held)
    worker = BackgroundDocketWorker(lambda: nullcontext(screen._docket))
    screen._worker = win._docket_worker = worker
    try:
        before = time.monotonic(); screen._on_print()
        assert time.monotonic()-before < .25
        assert entered.wait(2) and screen.busy
        heartbeat = []
        win.root.after(1, lambda: heartbeat.append(get_ident()))
        pump(win, lambda: bool(heartbeat))
        assert heartbeat == [owner] and screen.busy
        assert screen._run_search.instate(["disabled"])
        win._schedule_screen._on_run_now()
        assert "Wait for docket work" in win._status.get()
        release.set()
        pump(win, lambda: not screen.busy)
        text = win._status.get()
        assert "Filings: 1 discovered, 1 saved" in text
        assert ("incomplete" in text.lower()) == partial
        assert screen._run_search.instate(["!disabled"])
        assert screen._state.get() == "North Carolina"
    finally:
        release.set(); worker.close(wait=True)


def test_captcha_prompt_runs_on_tk_thread_and_cancel_releases_gate(harness, monkeypatch):
    win = harness.window; _login(win); _new_case(win)
    screen = win._docket_screen
    harness.portal.publish("20CVD006144-590"); harness.portal.captcha = True
    screen._label.set("attorney"); screen._bar_number.set("12345"); screen._on_save()
    threads = []
    monkeypatch.setattr(screen, "_on_captcha", lambda: threads.append(get_ident()))
    worker = BackgroundDocketWorker(lambda: nullcontext(screen._docket))
    screen._worker = win._docket_worker = worker
    try:
        screen._on_run()
        pump(win, lambda: not screen.busy)
        assert threads == [get_ident()]
    finally:
        worker.close(wait=True)


def test_shutdown_and_logout_wait_without_blocking_tk(harness, monkeypatch):
    win = harness.window; _login(win); _new_case(win)
    screen = win._docket_screen
    harness.portal.publish("20CVD006144-590")
    screen._label.set("attorney"); screen._bar_number.set("12345"); screen._on_save()
    started = Event()
    original = screen._docket.run
    def held(*args, **kwargs):
        started.set()
        while not kwargs["stop"]():
            time.sleep(.005)
        return original(*args, **kwargs)
    monkeypatch.setattr(screen._docket, "run", held)
    worker = BackgroundDocketWorker(lambda: nullcontext(screen._docket))
    screen._worker = win._docket_worker = worker
    screen._on_run(); assert started.wait(2)
    win._on_logout()
    assert win.session is not None
    pump(win, lambda: win.session is None)
    assert not screen.busy
    worker.close(wait=True)


@pytest.mark.parametrize("scheduled_action", ["_on_run_now", "_on_run_due", "_poll"])
@pytest.mark.parametrize("docket_action", ["_on_run", "_on_print", "_on_open_browser", "_on_delete"])
@pytest.mark.parametrize("with_worker", [False, True])
def test_scheduled_captcha_blocks_competing_docket_actions(
    harness, monkeypatch, scheduled_action, docket_action, with_worker,
):
    win = harness.window
    _login(win); _new_case(win)
    docket, schedule = win._docket_screen, win._schedule_screen
    harness.portal.publish("20CVD006144-590")
    harness.portal.captcha = True
    docket._label.set("attorney"); docket._bar_number.set("12345"); docket._on_save()
    docket._dest.insert(0, str(harness.tmp))
    worker = Mock(spec=DocketWorker) if with_worker else None
    docket._worker = worker
    schedule._enabled.set(True)
    schedule._min.set("5"); schedule._max.set("5"); schedule._on_configure()
    harness.clock.advance(5)
    attempted = []

    def during_captcha():
        assert schedule._running
        getattr(docket, docket_action)()
        attempted.append(win._status.get())

    def unexpected(*args, **kwargs):
        pytest.fail("Docket action used the portal or deleted a search during a scheduled run")

    monkeypatch.setattr(schedule, "_on_captcha", during_captcha)
    monkeypatch.setattr(docket, "_confirm", lambda _: True)
    # The schedule uses run itself; watch the extra run without blocking it.
    run = docket._docket.run
    calls = []

    def scheduled_run(*args, **kwargs):
        calls.append(True)
        assert len(calls) == 1
        return run(*args, **kwargs)

    monkeypatch.setattr(docket._docket, "run", scheduled_run)
    for method in ("print_dockets", "open_debug_browser", "delete_search"):
        monkeypatch.setattr(docket._docket, method, unexpected)
    getattr(schedule, scheduled_action)()

    assert attempted == ["Wait for scheduled docket work to finish."]
    assert not schedule._running and not docket.busy
    if worker:
        assert worker.mock_calls == []
