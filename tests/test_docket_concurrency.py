"""Cross-case downloads through isolated fake portal connections; no live portal."""

import csv
import json
import time
from dataclasses import replace
from threading import Barrier, Event, Lock, get_ident

import pytest

from contracts import (
    DOCKET_PHASE_DOWNLOAD, CaptchaUnsolvedError, IncompleteCollectionError, PortalError, SearchAbortedError,
)
from src.features._docket_files import CASE_FILE_INDEX, _DocumentPayload, _FilingBatch
from src.features.docket import _PlaywrightPortal, _ResultRow
from src.features import docket as docket_module
from src.testing.mocks import _simple_pdf
from tests.docket_fake import FakePortal
from tests.test_docket_production import world


@pytest.fixture
def concurrent_world(world, tmp_path, monkeypatch):
    searcher, parent, session, case, search = world
    parent._cases.clear()
    parent._order.clear()
    numbers = [f"C{i}" for i in range(7)]
    for number in numbers:
        parent.publish(number)
        parent.publish_document(number, "same-id", "filing.pdf", _simple_pdf([number]))
        doc, payload = parent.documents[number][0]
        parent.documents[number][0] = replace(doc, viewer_url=f"https://example.test/{number}"), payload
    monkeypatch.setattr(_FilingBatch, "PREFETCH_STAGGER_S", (0, 0))
    lock = Lock()
    workers = []
    state = {"live": 0, "peak": 0, "http": [], "fallback": [], "discover": lambda worker: None}

    class CasePortal(FakePortal):
        def __init__(self, row):
            super().__init__()
            self.number = row.case_number
            self._cases = {self.number: parent._cases[self.number]}
            self.documents = {self.number: parent.documents[self.number]}
            self.discovery_failures = parent.discovery_failures
            self.owner = None
            self.closed = False
            workers.append(self)

        def connect(self, on_captcha):
            self.owner = get_ident()
            super().connect(on_captcha)
            with lock:
                state["live"] += 1
                state["peak"] = max(state["peak"], state["live"])

        def close(self):
            assert get_ident() == self.owner
            self.closed = True
            with lock:
                state["live"] -= 1
            super().close()

        def print_docket(self, number):
            assert get_ident() == self.owner
            return super().print_docket(number)

        def iter_documents(self, *args):
            assert get_ident() == self.owner
            state["discover"](self)
            yield from super().iter_documents(*args)

        def refresh_http(self):
            assert get_ident() == self.owner

        def fetch_http(self, url, filename):
            assert get_ident() != self.owner
            barrier = state.get("barrier")
            if barrier and self.number in numbers[:3]:
                barrier.wait(timeout=5)
            with lock:
                state["http"].append(self.number)
            if self.number in state.get("blocked", ()):
                raise PortalError("direct_http_202")
            return _DocumentPayload(_simple_pdf([self.number]), filename, "application/pdf")

        def download_document(self, document, stop=None):
            assert get_ident() == self.owner
            state["fallback"].append(self.number)
            return super().download_document(document, stop)

    parent._case_portal = CasePortal
    return searcher, parent, session, case, search, numbers, workers, state


def _download(env, tmp_path, **callbacks):
    searcher, _, session, case, search, *_ = env
    return searcher.print_dockets(session, case.id, search.id, str(tmp_path), **callbacks)


def test_cases_overlap_but_are_bounded_and_keep_separate_manifests(concurrent_world, tmp_path):
    *_, numbers, workers, state = concurrent_world
    state["barrier"] = Barrier(3)
    caller = get_ident()
    result = _download(concurrent_world, tmp_path)
    assert result.saved == result.filings.saved == len(numbers)
    assert result.filings.complete and state["peak"] == 3
    assert sorted(state["http"]) == numbers and state["fallback"] == []
    assert all(worker.closed and worker.owner != caller for worker in workers)
    assert not concurrent_world[1].connected
    for number in numbers:
        manifest = json.loads((tmp_path / f"Case No. {number}" / ".prose-case-files.json").read_text())
        assert manifest["discovery"]["status"] == "complete"
        assert len(manifest["documents"]) == 1
    with (tmp_path / CASE_FILE_INDEX).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2 * len(numbers)
    assert {row["CaseNumber"] for row in rows} == set(numbers)


def test_blocked_http_keeps_serial_browser_fallback(concurrent_world, tmp_path):
    *_, state = concurrent_world
    state["blocked"] = {"C1"}
    result = _download(concurrent_world, tmp_path)
    assert result.filings.complete and result.filings.failed == 0
    assert state["fallback"] == ["C1"]


def test_incomplete_case_does_not_mark_other_cases_incomplete(concurrent_world, tmp_path):
    concurrent_world[1].discovery_failures.add("C1")
    with pytest.raises(IncompleteCollectionError) as caught:
        _download(concurrent_world, tmp_path)
    report = caught.value.print_result.filings
    assert report.saved == 7 and not report.complete
    assert {issue.case_number for issue in report.issues} == {"C1"}
    for number in ("C0", "C1", "C2"):
        manifest = json.loads((tmp_path / f"Case No. {number}" / ".prose-case-files.json").read_text())
        assert manifest["discovery"]["status"] == ("incomplete" if number == "C1" else "complete")


def test_cancel_drains_workers_and_preserves_completed_dockets(concurrent_world, tmp_path):
    *_, workers, state = concurrent_world
    gate = Barrier(3)
    cancelled = Event()

    def discover(worker):
        gate.wait(timeout=5)
        cancelled.set()

    state["discover"] = discover
    with pytest.raises(SearchAbortedError) as caught:
        _download(concurrent_world, tmp_path, stop=cancelled.is_set)
    assert caught.value.print_result.saved == 3
    assert len(workers) == 3 and all(worker.closed for worker in workers)
    assert not caught.value.print_result.filings.complete


def test_captcha_prompts_are_serialized(concurrent_world, tmp_path):
    *_, state = concurrent_world
    gate = Barrier(3)
    active = []
    calls = []

    def discover(worker):
        if worker.number in ("C0", "C1", "C2"):
            gate.wait(timeout=5)
            worker._on_captcha()

    def solve():
        assert not active
        active.append(True)
        time.sleep(0.02)
        calls.append(get_ident())
        active.pop()

    state["discover"] = discover
    assert _download(concurrent_world, tmp_path, on_captcha=solve).filings.complete
    assert len(calls) == 3


def test_cancel_from_progress_drains_and_reports_inflight_cases(concurrent_world, tmp_path):
    *_, workers, state = concurrent_world
    state["barrier"] = Barrier(3)

    def progress(tick):
        if tick.phase == DOCKET_PHASE_DOWNLOAD and tick.done:
            raise SearchAbortedError()

    with pytest.raises(SearchAbortedError) as caught:
        _download(concurrent_world, tmp_path, on_progress=progress)
    result = caught.value.print_result
    assert result.saved == 3 and len(workers) == 3
    assert all(worker.closed for worker in workers)
    assert result.saved + result.filings.saved == len(list(tmp_path.rglob("*.pdf")))


def test_batch_and_document_progress_use_the_same_callback_lock(concurrent_world, tmp_path, monkeypatch):
    locks = []

    class TrackedLock:
        def __init__(self):
            self.lock = Lock()
            self.owner = None
            locks.append(self)

        def __enter__(self):
            self.lock.acquire()
            self.owner = get_ident()

        def __exit__(self, *args):
            self.owner = None
            self.lock.release()

    monkeypatch.setattr(docket_module, "Lock", TrackedLock)

    def progress(tick):
        if tick.phase != DOCKET_PHASE_DOWNLOAD or tick.done < tick.total:
            assert locks[1].owner == get_ident()

    assert _download(concurrent_world, tmp_path, on_progress=progress).filings.complete


def test_unsolved_captcha_closes_all_workers(concurrent_world, tmp_path):
    *_, workers, state = concurrent_world

    def discover(worker):
        raise CaptchaUnsolvedError()

    state["discover"] = discover
    with pytest.raises(CaptchaUnsolvedError) as caught:
        _download(concurrent_world, tmp_path)
    assert not caught.value.print_result.filings.complete
    assert all(worker.closed for worker in workers)


def test_case_portal_factory_copies_only_configuration_and_one_row():
    parent = _PlaywrightPortal("http://127.0.0.1:9222", (0.1, 0.2))
    row = _ResultRow("C1", "https://example.test/roa")
    child = parent._case_portal(row)
    assert child._owns_page and child._rows == {"C1": row}
    assert child._cdp_url == parent._cdp_url and child._delay_range == parent._delay_range
    assert child._pw is child._browser is child._ctx is child._page is None
