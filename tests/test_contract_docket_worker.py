"""Worker contract tests: no Tk, browser, network, or real application data."""

from __future__ import annotations

import dataclasses
import time
from contextlib import contextmanager
from datetime import date
from threading import Event, get_ident

import pytest

from contracts import (
    AppError,
    DocketPrintResult,
    DocketWorkerBusyError,
    DocketWorkerClosedError,
    DocketWorkerEvent,
    DocketWorkerEventKind as Kind,
    IncompleteCollectionError,
    PortalError,
    Progress,
    SearchAbortedError,
    SearchMode,
    SearchParams,
    SearchRun,
    SearchRunStatus,
    SessionExpiredError,
    StorageError,
)
from src.testing.mocks import MockAuthenticator, MockCaseRegistry, MockDocketSearcher, MockPortal
from src.testing.mocks import _simple_pdf


class _Controller:
    def __init__(self):
        self.started = Event()
        self.release = Event()
        self.cleaned = Event()
        self.block = False
        self.captchas = 0
        self.failure = None
        self.factory_failure = None
        self.cleanup_failure = None
        self.lifecycle = []
        self.calls = []

    def gate(self, stop, on_captcha):
        self.started.set()
        if self.block:
            while not self.release.wait(0.01):
                if stop():
                    raise SearchAbortedError()
        for _ in range(self.captchas):
            on_captcha()
        if self.failure:
            raise self.failure


class _ControlledSearcher(MockDocketSearcher):
    def __init__(self, auth, cases, portal, controller):
        super().__init__(auth, cases, portal)
        self.controller = controller

    def run(self, session, case_id, search_id, on_progress=None, stop=None, on_captcha=None):
        self.controller.calls.append(("run", session, case_id, search_id, None, get_ident()))
        self.controller.gate(stop, on_captcha)
        return super().run(session, case_id, search_id, on_progress, stop, on_captcha)

    def print_dockets(self, session, case_id, search_id, dest_folder, on_progress=None, stop=None, on_captcha=None):
        self.controller.calls.append(("print", session, case_id, search_id, dest_folder, get_ident()))
        self.controller.gate(stop, on_captcha)
        return super().print_dockets(session, case_id, search_id, dest_folder, on_progress, stop, on_captcha)


@pytest.fixture
def world(docket_worker_builder):
    auth = MockAuthenticator(seed_demo=False)
    cases = MockCaseRegistry(auth)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20CVD006144-590")
    portal = MockPortal()
    portal.publish("20CVD006144-590", style="X v. Y", filed_date=date(2020, 5, 1))
    controller = _Controller()

    @contextmanager
    def open_searcher():
        controller.lifecycle.append(("open", get_ident()))
        try:
            if controller.factory_failure:
                raise controller.factory_failure
            searcher = _ControlledSearcher(auth, cases, portal, controller)
            searcher.save_search(session, case.id, "s", SearchParams(SearchMode.ATTORNEY, bar_number="1"))
            yield searcher
        finally:
            controller.lifecycle.append(("close", get_ident()))
            controller.cleaned.set()
            if controller.cleanup_failure:
                raise controller.cleanup_failure

    worker = docket_worker_builder(open_searcher)
    yield worker, controller, portal, auth, session, case
    controller.release.set()
    worker.close(wait=True)


def _until(worker, predicate, timeout=3):
    events = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events.extend(worker.events())
        if any(predicate(event) for event in events):
            return events
        Event().wait(0.005)
    pytest.fail(f"worker event did not arrive: {events}")


def _finished(worker):
    return _until(worker, lambda e: e.kind is Kind.FINISHED)


def test_worker_errors_are_app_errors_and_events_frozen():
    assert issubclass(DocketWorkerBusyError, AppError)
    assert issubclass(DocketWorkerClosedError, AppError)
    event = DocketWorkerEvent(1, Kind.CAPTCHA, prompt_id=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.job_id = 2


def test_factory_is_lazy(world):
    worker, ctl, *_ = world
    assert ctl.lifecycle == []
    assert worker.events() == ()


@pytest.mark.parametrize("incomplete", [False, True])
def test_finished_events_retain_filing_counts_on_success_and_discovery_error(world, tmp_path, incomplete):
    worker, ctl, portal, _, session, case = world
    portal.publish_document("20CVD006144-590", "d1", "Original.pdf", _simple_pdf(["original"]))
    if incomplete:
        portal.discovery_failures.add("20CVD006144-590")
    worker.start_print(session, case.id, 1, str(tmp_path))
    terminal = _finished(worker)[-1]
    result = terminal.error.print_result if terminal.error else terminal.result
    assert result.filings.saved == 1 and result.filings.discovered == 1
    assert result.filings.complete is not incomplete
    assert isinstance(terminal.error, IncompleteCollectionError) is incomplete


@pytest.mark.parametrize("download", [False, True])
def test_start_is_nonblocking_and_owns_resources_off_caller_thread(world, tmp_path, download):
    worker, ctl, _, _, session, case = world
    caller = get_ident()
    ctl.block = True
    if download:
        job = worker.start_print(session, case.id, 1, str(tmp_path))
    else:
        job = worker.start_run(session, case.id, 1)
    assert ctl.started.wait(2), "caller returned while the operation was still blocked"
    assert not ctl.cleaned.is_set()
    with pytest.raises(DocketWorkerBusyError):
        worker.start_run(session, case.id, 1)
    ctl.release.set()
    events = _finished(worker)
    terminal = events[-1]
    assert terminal.kind is Kind.FINISHED and terminal.error is None
    assert isinstance(terminal.result, DocketPrintResult if download else SearchRun)
    assert all(e.job_id == job for e in events)
    assert sum(e.kind is Kind.FINISHED for e in events) == 1
    assert any(isinstance(e.progress, Progress) for e in events)
    assert ctl.cleaned.is_set(), "terminal event is published after cleanup"
    threads = {thread for _, thread in ctl.lifecycle} | {call[-1] for call in ctl.calls}
    assert len(threads) == 1 and caller not in threads
    assert ctl.calls[0][1:4] == (session, case.id, 1)
    assert ctl.calls[0][4] == (str(tmp_path) if download else None)
    assert worker.events() == ()


@pytest.mark.parametrize("failure", [PortalError("portal"), RuntimeError("unexpected"), SystemExit("worker exit")])
def test_execution_errors_keep_their_original_type_and_data(world, failure):
    worker, ctl, _, _, session, case = world
    ctl.failure = failure
    worker.start_run(session, case.id, 1)
    terminal = _finished(worker)[-1]
    assert terminal.error is failure and terminal.result is None
    assert ctl.cleaned.is_set()


@pytest.mark.parametrize("download", [False, True])
def test_incomplete_collection_preserves_partial_summary(world, tmp_path, download):
    worker, _, portal, _, session, case = world
    portal.incomplete = ("Grid", 2, "navigation_timeout")
    if download:
        worker.start_print(session, case.id, 1, str(tmp_path))
    else:
        worker.start_run(session, case.id, 1)
    error = _finished(worker)[-1].error
    assert isinstance(error, IncompleteCollectionError)
    assert (error.scope, error.page, error.reason) == portal.incomplete
    if download:
        assert error.print_result.saved == 1 and error.print_result.failed == 0
        assert len(list(tmp_path.rglob("*.pdf"))) == 1
    else:
        assert error.run.status is SearchRunStatus.FAILED and error.run.cases_seen == 1


def test_session_validation_errors_are_delivered_as_events(world):
    worker, _, _, auth, session, case = world
    auth.logout(session)
    worker.start_run(session, case.id, 1)
    assert isinstance(_finished(worker)[-1].error, SessionExpiredError)


def test_human_gate_waits_for_matching_prompt_and_rejects_stale_replies(world):
    worker, ctl, _, _, session, case = world
    ctl.captchas = 2
    job = worker.start_run(session, case.id, 1)
    first = _until(worker, lambda e: e.kind is Kind.CAPTCHA)[-1]
    worker.answer_captcha(job + 1, first.prompt_id)
    worker.answer_captcha(job, first.prompt_id + 1)
    assert not ctl.cleaned.is_set() and worker.events() == ()
    worker.answer_captcha(job, first.prompt_id)
    second = _until(worker, lambda e: e.kind is Kind.CAPTCHA)[-1]
    assert second.prompt_id != first.prompt_id
    worker.answer_captcha(job, first.prompt_id)
    assert not ctl.cleaned.is_set() and worker.events() == ()
    worker.answer_captcha(job, second.prompt_id)
    assert _finished(worker)[-1].error is None


@pytest.mark.parametrize("closing", [False, True])
def test_cancellation_or_close_releases_pending_human_gate(world, closing):
    worker, ctl, _, _, session, case = world
    ctl.captchas = 1
    job = worker.start_run(session, case.id, 1)
    _until(worker, lambda e: e.kind is Kind.CAPTCHA)
    if closing:
        worker.close()  # nonblocking; caller keeps polling
    else:
        worker.cancel(job)
    terminal = _finished(worker)[-1]
    assert isinstance(terminal.error, SearchAbortedError)
    assert ctl.cleaned.is_set()


def test_jobs_can_be_retried_after_failure_and_stale_cancel_does_not_hit_next_job(world):
    worker, ctl, _, _, session, case = world
    ctl.failure = PortalError("retry")
    first = worker.start_run(session, case.id, 1)
    assert isinstance(_finished(worker)[-1].error, PortalError)
    ctl.failure = None
    ctl.block = True
    ctl.started.clear()
    ctl.cleaned.clear()
    second = worker.start_run(session, case.id, 1)
    assert second != first and ctl.started.wait(2)
    worker.cancel(first)
    ctl.release.set()
    assert _finished(worker)[-1].error is None


def test_closed_worker_rejects_jobs_and_close_is_idempotent(world):
    worker, ctl, _, _, session, case = world
    worker.close()
    worker.close(wait=True)
    worker.cancel(1)
    worker.answer_captcha(1, 1)
    with pytest.raises(DocketWorkerClosedError):
        worker.start_print(session, case.id, 1, "unused")
    assert ctl.lifecycle == []


@pytest.mark.parametrize("where", ["factory_failure", "cleanup_failure"])
def test_resource_factory_errors_produce_one_terminal_event(world, where):
    worker, ctl, _, _, session, case = world
    failure = StorageError(where)
    setattr(ctl, where, failure)
    worker.start_run(session, case.id, 1)
    events = _finished(worker)
    assert events[-1].error is failure
    assert sum(e.kind is Kind.FINISHED for e in events) == 1
    assert ctl.cleaned.is_set()
