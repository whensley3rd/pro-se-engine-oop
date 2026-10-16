# Background docket work: chunk 1

Historical foundation handoff. The subsequent [case-file implementation](docket-case-files.md)
now connects this worker through the production/mock containers and Tk event poller.
The chunk 1 findings and integration requirements below are retained for context.

The worker foundation is implemented. The current GUI handlers and builders
remain unchanged; downloads still run synchronously until chunk 2 connects
the UI. No running application, real database, or portal session was used
for this implementation's tests. Restarting is not needed for chunk 1.

## Contract and implementation

`contracts/docket_worker.py` defines `DocketWorker` and frozen events.
`BackgroundDocketWorker` implements it without Tk or application-service
references. `build_docket_worker(db_path, cdp_url=...)` constructs an idle
runner without starting a thread or opening the database/browser.

Each submitted operation captures its session/case/search/destination,
creates its resources on a background thread, and closes those resources
there before publishing exactly one FINISHED event. One operation is active
per runner; a second submission raises `DocketWorkerBusyError` instead of
queuing another operation against the same portal tab.

The production context creates a new authenticator, case registry, and
docket searcher, each with its own SQLite connection. Playwright is created,
used, and detached inside the operation on that same worker thread. Session
validation uses the existing database's session records. Worker construction
disables interrupted-run recovery so it cannot mark another live run failed;
normal application startup retains the existing recovery behavior.

Events carry progress, a numbered human CAPTCHA request, or a terminal
result/error. `IncompleteCollectionError` retains its finalized run/PDF
summary. CAPTCHA acknowledgement requires matching job and prompt ids;
stale replies and stale cancellation requests do nothing. The worker never
solves CAPTCHA or calls UI callbacks. Cancellation uses the existing stop
checks and releases a pending human gate; it does not forcibly stop browser
requests or close the user's Chrome.

`close()` requests cancellation and returns immediately. `close(wait=True)`
is for tests/non-UI lifecycle management and waits for cleanup. Context
construction failures also close resources that were already opened.

## Chunk 2 integration requirements

- Inject the worker through the container using contracts only in the UI.
  Do not pass the existing UI-owned production service objects into a thread.
- Submit from the handler; use Tk `after` to drain `events()` on Tk's thread.
  All widget updates, progress rendering, and CAPTCHA dialogs stay on Tk.
- Track the captured job context; selection changes must not retarget work
  or render results under a different case. Preserve current partial-result
  counts, error translation, layout, and the State placeholder.
- Coordinate portal actions while busy, including scheduled/manual searches,
  so another operation cannot navigate the same debug tab. Prevent deletion
  of the active saved search. Provide mock wiring with consistent shared data.
- On shutdown/logout, request cancellation without blocking Tk; finish resource
  cleanup before exiting the process. Do not destroy the window and terminate
  its daemon worker in the middle of a PDF write. Interactive Stop controls
  and shutdown UX belong to the subsequent UI/cancellation increments.

## Verification

Tests cover nonblocking submission, resource ownership and cleanup, errors,
partial run/PDF results, session expiry/logout, single-operation admission,
stale CAPTCHA/cancel ids, cooperative cancellation, retry, and constructor
and thread-launch failures. Production tests use temporary SQLite databases
and a fake portal with thread checks. GUI responsiveness and live-portal
verification remain for the UI integration increment.

Final checks: 697 passed, two Tk startup skips, and two existing OCR dependency
deprecation warnings in the full suite. Both skipped UI tests passed when run
individually in fresh processes. All 30 worker tests passed. Boundary validation
and `git diff --check` passed.
