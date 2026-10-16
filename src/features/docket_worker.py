"""UI-independent background docket runner; dependencies are created on its thread."""

from __future__ import annotations

import itertools
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from queue import Empty, SimpleQueue
from threading import Event, Lock, Thread, current_thread
from typing import Callable

from contracts import (
    DocketSearcher,
    DocketWorker,
    DocketWorkerBusyError,
    DocketWorkerClosedError,
    DocketWorkerEvent,
    DocketWorkerEventKind,
    Progress,
    SearchAbortedError,
    Session,
    StorageError,
)


@dataclass
class _Job:
    id: int
    session: Session
    case_id: int
    search_id: int
    dest_folder: str | None
    stopped: Event = field(default_factory=Event)
    captcha_reply: Event = field(default_factory=Event)
    prompt_id: int | None = None


class BackgroundDocketWorker(DocketWorker):
    """One job at a time, with fresh resources from an injected context factory.

    ``open_searcher`` is invoked/entered/exited exclusively on the background
    thread. It must construct a worker-owned service graph and close it on
    exit, including partial construction failures. No existing UI-side
    SQLite connection or Playwright object should be captured by the factory.
    Construction of this runner starts no threads and opens no resources.
    """

    def __init__(self, open_searcher: Callable[[], AbstractContextManager[DocketSearcher]]) -> None:
        self._open_searcher = open_searcher
        self._lock = Lock()
        self._queue: SimpleQueue[DocketWorkerEvent] = SimpleQueue()
        self._job_ids = itertools.count(1)
        self._prompt_ids = itertools.count(1)
        self._active: _Job | None = None
        self._thread: Thread | None = None
        self._closed = False

    def start_run(self, session: Session, case_id: int, search_id: int) -> int:
        return self._start(session, case_id, search_id, None)

    def start_print(self, session: Session, case_id: int, search_id: int, dest_folder: str) -> int:
        return self._start(session, case_id, search_id, dest_folder)

    def events(self) -> tuple[DocketWorkerEvent, ...]:
        events = []
        while True:
            try:
                events.append(self._queue.get_nowait())
            except Empty:
                return tuple(events)

    def answer_captcha(self, job_id: int, prompt_id: int) -> None:
        with self._lock:
            job = self._active
            if job is not None and job.id == job_id and job.prompt_id == prompt_id:
                job.captcha_reply.set()

    def cancel(self, job_id: int) -> None:
        with self._lock:
            if self._active is not None and self._active.id == job_id:
                self._active.stopped.set()
                self._active.captcha_reply.set()

    def close(self, wait: bool = False) -> None:
        with self._lock:
            self._closed = True
            if self._active is not None:
                self._active.stopped.set()
                self._active.captcha_reply.set()
            thread = self._thread
        if wait and thread is not None and thread is not current_thread():
            thread.join()

    def _start(self, session: Session, case_id: int, search_id: int, dest_folder: str | None) -> int:
        with self._lock:
            if self._closed:
                raise DocketWorkerClosedError()
            if self._active is not None:
                raise DocketWorkerBusyError()
            job = _Job(next(self._job_ids), session, case_id, search_id, dest_folder)
            previous_thread = self._thread
            try:
                thread = Thread(target=self._execute, args=(job,), name=f"docket-worker-{job.id}", daemon=True)
                self._active = job
                self._thread = thread
                thread.start()
            except Exception as exc:
                self._active = None
                self._thread = previous_thread
                raise StorageError(str(exc)) from exc
            return job.id

    @staticmethod
    def _check_cancelled(job: _Job) -> None:
        if job.stopped.is_set():
            raise SearchAbortedError()

    def _progress(self, job: _Job, progress: Progress) -> None:
        self._check_cancelled(job)
        self._queue.put(DocketWorkerEvent(job.id, DocketWorkerEventKind.PROGRESS, progress=progress))

    def _captcha(self, job: _Job) -> None:
        with self._lock:
            self._check_cancelled(job)
            job.captcha_reply.clear()
            job.prompt_id = next(self._prompt_ids)
            self._queue.put(DocketWorkerEvent(job.id, DocketWorkerEventKind.CAPTCHA, prompt_id=job.prompt_id))
        try:
            while not job.captcha_reply.wait(0.1):
                self._check_cancelled(job)
            self._check_cancelled(job)
        finally:
            with self._lock:
                job.prompt_id = None

    def _execute(self, job: _Job) -> None:
        result = None
        error = None
        try:
            self._check_cancelled(job)
            with self._open_searcher() as searcher:
                self._check_cancelled(job)
                callbacks = {
                    "on_progress": lambda p: self._progress(job, p),
                    "stop": job.stopped.is_set,
                    "on_captcha": lambda: self._captcha(job),
                }
                if job.dest_folder is None:
                    result = searcher.run(job.session, job.case_id, job.search_id, **callbacks)
                else:
                    result = searcher.print_dockets(job.session, job.case_id, job.search_id, job.dest_folder, **callbacks)
        except BaseException as exc:
            error = exc
        finally:
            with self._lock:
                self._active = None
                self._queue.put(DocketWorkerEvent(
                    job.id, DocketWorkerEventKind.FINISHED,
                    result=result if error is None else None, error=error,
                ))
