"""Worker-owned SQLite and portal lifecycle, using temporary data and a fake portal."""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone
from threading import Event, get_ident

import pytest

from contracts import (
    DocketWorker,
    DocketWorkerEventKind as Kind,
    IncompleteCollectionError,
    SearchAbortedError,
    SearchMode,
    SearchParams,
    SearchRunStatus,
    SessionExpiredError,
    StorageError,
)
from src.container import build_docket_worker
from src.container import docket_worker as factory_module
from src.features import ProductionAuthenticator, ProductionCaseRegistry, ProductionDocketSearcher
from src.features import docket as docket_module
from src.features import docket_worker as worker_module
from tests.docket_fake import FakePortal


def _finished(worker):
    deadline = time.monotonic() + 5
    events = []
    while time.monotonic() < deadline:
        events.extend(worker.events())
        if any(e.kind is Kind.FINISHED for e in events):
            assert events[-1].kind is Kind.FINISHED
            return events[-1]
        Event().wait(0.005)
    pytest.fail(f"terminal event missing: {events}")


class _Control:
    def __init__(self):
        self.entered = Event()
        self.release = Event()
        self.hold = False
        self.incomplete = None
        self.calls = []
        self.connections = []
        self.closed = []
        self.schema_fail_at = None
        self.schemas = 0


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    auth = ProductionAuthenticator(db, pbkdf2_iterations=1000)
    cases = ProductionCaseRegistry(db, auth)
    docket = ProductionDocketSearcher(db, auth, cases)
    auth.register("alice", "correct horse")
    session = auth.login("alice", "correct horse")
    case = cases.create_case(session, "20CVD006144-590")
    search = docket.save_search(session, case.id, "s", SearchParams(SearchMode.ATTORNEY, bar_number="1"))
    ctl = _Control()
    connect = sqlite3.connect

    class TrackedConnection(sqlite3.Connection):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            ctl.connections.append((id(self), get_ident()))

        def executescript(self, script):
            ctl.schemas += 1
            if ctl.schema_fail_at == ctl.schemas:
                raise sqlite3.OperationalError("schema failed")
            return super().executescript(script)

        def close(self):
            ctl.closed.append((id(self), get_ident()))
            super().close()

    def tracked_connect(*args, **kwargs):
        return connect(*args, factory=TrackedConnection, **kwargs)

    class OwnedPortal(FakePortal):
        def __init__(self, cdp_url, delay_range):
            super().__init__()
            self.owner = get_ident()
            self._record("construct")
            self.publish("20CVD006144-590", style="X v. Y")
            self.incomplete = ctl.incomplete

        def _record(self, name):
            assert get_ident() == self.owner
            ctl.calls.append((name, self.owner))

        def connect(self, on_captcha):
            self._record("connect")
            return super().connect(on_captcha)

        def close(self):
            self._record("detach")
            return super().close()

        def search(self, params, on_progress=None, stop=None):
            self._record("search")
            ctl.entered.set()
            if ctl.hold:
                while not ctl.release.wait(0.01):
                    if stop and stop():
                        raise SearchAbortedError()
            return super().search(params, on_progress, stop)

        def fetch_case(self, number):
            self._record("fetch")
            return super().fetch_case(number)

        def print_docket(self, number):
            self._record("print")
            return super().print_docket(number)

    monkeypatch.setattr(sqlite3, "connect", tracked_connect)
    monkeypatch.setattr(docket_module, "_PlaywrightPortal", OwnedPortal)
    worker = build_docket_worker(db, cdp_url="http://127.0.0.1:9", delay_range=(0, 0))
    yield worker, ctl, auth, cases, docket, session, case, search, tmp_path
    ctl.release.set()
    worker.close(wait=True)
    docket._close()
    cases._close()
    auth._close()


def test_builder_is_lazy_and_requires_a_shared_on_disk_database(tmp_path):
    db = tmp_path / "does-not-exist.db"
    worker = build_docket_worker(db, cdp_url="http://127.0.0.1:9")
    try:
        assert isinstance(worker, DocketWorker)
        assert not db.exists()
        assert worker.events() == ()
    finally:
        worker.close(wait=True)
    with pytest.raises(ValueError):
        build_docket_worker(":memory:", cdp_url="http://127.0.0.1:9")


def test_named_attorney_workspace_downloads_multiple_cases_with_worker_owned_resources(world, monkeypatch):
    from src.testing.mocks import _simple_pdf
    worker, ctl, auth, cases, docket, session, old_case, old_search, dest = world
    workspace = cases.create_workspace(session, 'Bannon')
    saved = docket.save_search(session, workspace.id, 'attorney', SearchParams(SearchMode.ATTORNEY, bar_number='12345'))
    base = docket_module._PlaywrightPortal
    class AttorneyPortal(base):
        def __init__(self, cdp_url, delay_range):
            super().__init__(cdp_url, delay_range)
            self.publish('21CVS002048-910')
            for number, identity in [('20CVD006144-590','one'), ('21CVS002048-910','two')]:
                self.publish_document(number, identity, 'Original.pdf', _simple_pdf([identity]))

        def search(self, params, on_progress=None, stop=None):
            assert params.bar_number == '12345' and params.case_number == ''
            return super().search(params, on_progress, stop)

        def download_document(self, document, stop=None):
            self._record('original_document')
            return super().download_document(document, stop)
    monkeypatch.setattr(docket_module, '_PlaywrightPortal', AttorneyPortal)
    worker.start_print(session, workspace.id, saved.id, str(dest))
    terminal = _finished(worker)
    assert terminal.error is None
    assert terminal.result.saved == 2 and terminal.result.filings.saved == 2
    assert terminal.result.filings.complete
    assert len(list(dest.glob('Case No. */Case Events/*.pdf'))) == 2
    assert cases.get_case(session, workspace.id).case_number == ''
    assert docket.searches(session, old_case.id) == [old_search]
    assert len(ctl.connections) == len(ctl.closed) == 3
    assert all(thread != get_ident() for _, thread in ctl.connections)


@pytest.mark.parametrize("download", [False, True])
def test_worker_has_three_own_connections_and_portal_lifecycle_on_one_thread(world, download):
    worker, ctl, auth, cases, docket, session, case, search, dest = world
    caller = get_ident()
    ctl.hold = True
    if download:
        worker.start_print(session, case.id, search.id, str(dest))
    else:
        worker.start_run(session, case.id, search.id)
    assert ctl.entered.wait(3)
    assert len(ctl.connections) == 3 and ctl.closed == []
    assert all(thread != caller for _, thread in ctl.connections)
    assert {id(auth._db), id(cases._db), id(docket._db)}.isdisjoint(conn for conn, _ in ctl.connections)
    # UI-side services remain usable while portal work is blocked.
    assert auth.current_user(session) == session.user
    assert cases.get_case(session, case.id) == case
    assert docket.searches(session, case.id) == [search]
    ctl.release.set()
    terminal = _finished(worker)
    assert terminal.error is None
    assert len(ctl.closed) == 3 and set(ctl.connections) == set(ctl.closed)
    assert len({thread for _, thread in ctl.calls + ctl.connections}) == 1
    assert [name for name, _ in ctl.calls].count("detach") == 1
    if download:
        assert terminal.result.saved == 1 and len(list(dest.rglob("*.pdf"))) == 1
    else:
        assert terminal.result.status is SearchRunStatus.COMPLETE
        assert docket.runs(session, case.id, search.id)[0] == terminal.result
    assert auth.current_user(session) == session.user


def test_worker_construction_does_not_mark_a_live_run_interrupted(world):
    worker, _, _, _, docket, session, case, search, dest = world
    live_id = docket._write(
        "INSERT INTO docket_runs (search_id, started_at, status) VALUES (?, ?, ?)",
        (search.id, datetime.now(timezone.utc).isoformat(), SearchRunStatus.RUNNING.value),
    )
    worker.start_print(session, case.id, search.id, str(dest))
    assert _finished(worker).error is None
    live = next(r for r in docket.runs(session, case.id, search.id) if r.id == live_id)
    assert live.status is SearchRunStatus.RUNNING and live.finished_at is None and live.error == ""


def test_worker_cancellation_records_aborted_run_and_closes_owned_resources(world):
    worker, ctl, _, _, docket, session, case, search, _ = world
    ctl.hold = True
    job = worker.start_run(session, case.id, search.id)
    assert ctl.entered.wait(3)
    worker.cancel(job)
    assert isinstance(_finished(worker).error, SearchAbortedError)
    assert docket.runs(session, case.id, search.id)[0].status is SearchRunStatus.ABORTED
    assert set(ctl.connections) == set(ctl.closed)


@pytest.mark.parametrize("download", [False, True])
def test_worker_keeps_pagination_partial_results_and_finalized_summary(world, download):
    worker, ctl, _, _, docket, session, case, search, dest = world
    ctl.incomplete = ("Grid", 2, "navigation_timeout")
    if download:
        worker.start_print(session, case.id, search.id, str(dest))
    else:
        worker.start_run(session, case.id, search.id)
    terminal = _finished(worker)
    assert isinstance(terminal.error, IncompleteCollectionError)
    assert set(ctl.connections) == set(ctl.closed)
    if download:
        assert terminal.error.print_result.saved == 1
        assert len(list(dest.rglob("*.pdf"))) == 1
    else:
        run = terminal.error.run
        assert run.status is SearchRunStatus.FAILED and run.cases_seen == 1
        assert docket.runs(session, case.id, search.id)[0] == run
        assert len(docket.cases(session, case.id, search.id)) == 1
        assert docket.searches(session, case.id)[0].last_run_at is None


def test_worker_observes_logout_in_shared_session_store(world):
    worker, ctl, auth, _, _, session, case, search, _ = world
    auth.logout(session)
    worker.start_run(session, case.id, search.id)
    assert isinstance(_finished(worker).error, SessionExpiredError)
    assert ctl.calls == [], "no browser interaction for an invalid session"
    assert set(ctl.connections) == set(ctl.closed)


@pytest.mark.parametrize("stage", [1, 2, 3])
def test_partial_constructor_failure_closes_every_opened_connection(world, stage):
    worker, ctl, _, _, _, session, case, search, _ = world
    ctl.schema_fail_at = stage
    worker.start_run(session, case.id, search.id)
    assert isinstance(_finished(worker).error, StorageError)
    assert len(ctl.connections) == len(ctl.closed) == stage
    assert set(ctl.connections) == set(ctl.closed)
    assert ctl.calls == []


def test_factory_failure_releases_prior_services_and_worker_can_retry(world, monkeypatch):
    worker, ctl, _, _, _, session, case, search, _ = world
    constructor = factory_module.ProductionDocketSearcher

    def fail(*args, **kwargs):
        raise StorageError("searcher construction failed")

    monkeypatch.setattr(factory_module, "ProductionDocketSearcher", fail)
    worker.start_run(session, case.id, search.id)
    assert isinstance(_finished(worker).error, StorageError)
    assert len(ctl.connections) == len(ctl.closed) == 2
    assert set(ctl.connections) == set(ctl.closed)
    monkeypatch.setattr(factory_module, "ProductionDocketSearcher", constructor)
    worker.start_run(session, case.id, search.id)
    assert _finished(worker).error is None
    assert len(ctl.connections) == len(ctl.closed) == 5


def test_thread_start_failure_does_not_leave_worker_busy_or_open_resources(world, monkeypatch):
    worker, ctl, _, _, _, session, case, search, _ = world
    start = worker_module.Thread.start

    def fail(thread):
        raise RuntimeError("cannot start thread")

    monkeypatch.setattr(worker_module.Thread, "start", fail)
    with pytest.raises(StorageError, match="cannot start thread"):
        worker.start_run(session, case.id, search.id)
    assert ctl.connections == [] and ctl.calls == [] and worker.events() == ()
    monkeypatch.setattr(worker_module.Thread, "start", start)
    worker.start_run(session, case.id, search.id)
    assert _finished(worker).error is None
