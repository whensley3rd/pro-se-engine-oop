"""ensure_debug_browser: launch Chrome only when the CDP endpoint is down."""
from __future__ import annotations

import pytest

from app import scraper


def test_no_launch_when_already_reachable(monkeypatch):
    monkeypatch.setattr(scraper, "cdp_reachable", lambda url, timeout=2.0: True)
    launched = []
    monkeypatch.setattr(scraper.subprocess, "Popen", lambda *a, **k: launched.append(a))
    scraper.ensure_debug_browser("http://127.0.0.1:9222", lambda m: None)
    assert launched == []


def test_launches_with_port_and_search_url_then_waits(monkeypatch):
    calls = {"n": 0}

    def reachable(url, timeout=2.0):
        calls["n"] += 1
        return calls["n"] >= 3          # down, down, then up after launch

    monkeypatch.setattr(scraper, "cdp_reachable", reachable)
    monkeypatch.setattr(scraper, "find_chrome", lambda: "C:/chrome.exe")
    monkeypatch.setattr(scraper.time, "sleep", lambda s: None)
    launched = []
    monkeypatch.setattr(scraper.subprocess, "Popen", lambda args, **k: launched.append(args))
    scraper.ensure_debug_browser("http://127.0.0.1:9222", lambda m: None)
    assert len(launched) == 1
    args = launched[0]
    assert args[0] == "C:/chrome.exe"
    assert "--remote-debugging-port=9222" in args
    assert scraper.SEARCH_URL in args
    assert any(a.startswith("--user-data-dir=") for a in args)


def test_non_local_url_is_not_launched(monkeypatch):
    monkeypatch.setattr(scraper, "cdp_reachable", lambda url, timeout=2.0: False)
    launched = []
    monkeypatch.setattr(scraper.subprocess, "Popen", lambda *a, **k: launched.append(a))
    with pytest.raises(RuntimeError, match="not a local address"):
        scraper.ensure_debug_browser("http://10.0.0.5:9222", lambda m: None)
    assert launched == []


def test_missing_chrome_raises(monkeypatch):
    monkeypatch.setattr(scraper, "cdp_reachable", lambda url, timeout=2.0: False)
    monkeypatch.setattr(scraper, "find_chrome", lambda: None)
    with pytest.raises(RuntimeError, match="chrome.exe was not"):
        scraper.ensure_debug_browser("http://127.0.0.1:9222", lambda m: None)


def test_never_comes_up_raises(monkeypatch):
    monkeypatch.setattr(scraper, "cdp_reachable", lambda url, timeout=2.0: False)
    monkeypatch.setattr(scraper, "find_chrome", lambda: "C:/chrome.exe")
    monkeypatch.setattr(scraper.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(scraper.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="did not come up"):
        scraper.ensure_debug_browser("http://127.0.0.1:9222", lambda m: None, wait_s=0.0)
