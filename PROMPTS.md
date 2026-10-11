# Session prompts

Copy the block for the session you are starting. Every session also gets
`CLAUDE.md` automatically and should be pointed at `contracts/`.

---

## Session 0: Architect (the contract)

> I am building an app with a separated UI and business-logic layer. The
> contract lives in `contracts/`, one module per feature, re-exported from
> `contracts/__init__.py`. Write (or amend) the abstract base classes, frozen
> dataclasses and exception hierarchy for `<feature>`. Complete type hints and
> docstrings that state every exception each method may raise. Interfaces
> return raw data or raise `contracts` exceptions; they never return display
> strings. Do not write implementations or UI code. Then add contract tests
> under `tests/test_contract_<feature>.py` that any implementation must pass.

---

## Session A: UI (the shell)

> You are building the UI for this application against `contracts/`.
>
> Constraints:
> - Do not write any business logic or data-processing code. No `sqlite3`,
>   `requests`, file I/O or computation in `src/ui/`.
> - Use dependency injection. `MainWindow` accepts instances of every
>   `contracts` ABC through its constructor and never instantiates a feature
>   class.
> - Every button handler parses input, makes exactly one interface call, and
>   renders the result or the exception. Exception-to-text lives only in
>   `src/ui/errors.py`.
> - Keep `src/ui/mocks.py` contract-complete so `python main.py --mock` and
>   the contract tests keep passing.
> - Run `python -m pytest` before you finish.

---

## Session B, C, ...: Feature (a worker)

> Write the concrete, production-ready implementation of
> `contracts.<Interface>` in `src/features/<feature>.py`.
>
> Constraints:
> - Strict OOP. One public class, `<Name>`, that implements the ABC exactly:
>   same method names, parameters, return types and exceptions. Private
>   helper methods, classes and functions are fine.
> - Do not write any UI code or display strings. Return the dataclasses and
>   raise the exceptions defined in `contracts/`. Wrap storage failures in
>   `StorageError`.
> - Validate domain rules (password policy, empty input) here; the UI handles
>   syntax.
> - Register your class in `IMPLEMENTATIONS` in `tests/conftest.py` and make
>   `python -m pytest` pass. Do not edit the contract tests to make them pass;
>   if the contract is wrong, say so and stop.
> - If you need something the contract does not give you, do not change your
>   own signature. Propose the change to `contracts/` in your final message.

---

## Session D: Integration (the wire-up)

> Wire the implementations together in `src/container/wiring.py` and
> `main.py`. The container is the only package that may import both
> `src.ui` and `src.features`. Add a builder per environment (`build_mock`,
> `build_production`, ...) rather than branching inside the UI or features.
> Run `python main.py --mock`, `python main.py`, and `python -m pytest`.

---

## Rules for maintaining this workflow

1. Never let the UI session write SQL, API calls or file-system operations.
   If it tries to `import sqlite3` or `import requests`, reject it and push
   that work behind an interface method.
2. Never let a feature session format strings for display. Feature objects
   return raw data or raise exceptions. The UI translates a
   `StorageError` into a status-bar message.
3. When a feature needs to change, update the contract first. Then hand the
   updated `contracts/` to the UI session and tell it to update its calls.
4. The contract tests are the acceptance gate. A feature class is done when
   it passes the same tests as the mock. The boundary linter is the
   structural gate. Both run under `python -m pytest`.

---

# Parallel sessions (porting from pro-se-litigation-engine)

Each session runs in **its own git worktree** (a sibling folder on its own
branch), never in the main checkout and never in another session's folder.
The working engine being ported is
`C:\Users\hensl\Documents\GitHub\pro-se-litigation-engine`: read it, never
edit it.

## Rules every parallel session follows

1. **Stay in your worktree and on your branch.** Do not switch branches, do
   not merge into `main`, do not push. The owner merges.
2. **Only the architect session edits `contracts/` or `tests/test_contract_*`.**
   If the contract looks wrong or is missing something, stop and say so in
   your final message with the exact change you propose. Do not work around it.
3. **Port, don't reinvent.** Start from the original module named in your
   prompt, keep its proven behaviour, and fit it to the ABC exactly.
4. **The litigation rules carry over:** originals are never written,
   intake is content-blind, the classifier pauses on unknown and never
   guesses, nothing but a human-gated promotion writes `Doc_Inventory`, and
   nothing is classified from a filename or folder path.
5. **Shared files you will touch** (expect small merge overlaps, keep your
   edits to your own lines): `tests/conftest.py` (your builder and table
   entry), `src/features/__init__.py` (your export), `pyproject.toml` (your
   dependency, with a comment saying which feature needs it).
6. **Done means:** `python -m pytest` passes, `python tools/validate_boundaries.py`
   is clean, your work is committed on your branch, and your final message
   lists what you built, what you could not, and any proposed contract change.

## A: Normalizer (feature)

> Worktree `../oop-normalize`, branch `feature/normalize`. Implement
> `contracts.Normalizer` as `ProductionNormalizer` in
> `src/features/normalize.py`, porting
> `pro-se-litigation-engine/app/normalize.py` (flatten, unzip, convert, OCR,
> manifest). The source tree is read-only; everything derived goes in the
> case workspace. Missing external tools raise `ToolUnavailableError` before
> anything is written. Register the builder in `NORMALIZE_IMPLEMENTATIONS`.
> Follow "Session B, C, ...: Feature" above.

## B: Catalog stack (feature, one session for all five)

> Worktree `../oop-catalog`, branch `feature/catalog`. Implement
> `Vocabulary`, `DocTypeRegistry`, `RuleLibrary`, `Classifier` and
> `ProposalReview` in `src/features/` (one module each), porting
> `pro-se-litigation-engine/app/registry.py`, `matching.py`, `classifier.py`
> (including the resume fix in commit `e29e3a6`: a resumed run pauses again
> on the file it was aborted at) and `proposals.py`, with
> `app/doc_types/*.yaml` and `docs/spec_gate/03_vocabulary_draft.csv` as the
> starting registry and vocabulary. Read the original repo's
> `SCANNER_OPERATING_RULES.md` and `CATALOGING_RULES_DESIGN.md` first. Add one
> `CATALOG_IMPLEMENTATIONS` builder returning a `CatalogHarness`.
> Follow "Session B, C, ...: Feature" above.

## C: Docket searcher (feature)

> Worktree `../oop-docket`, branch `feature/docket`. Implement
> `contracts.DocketSearcher` as `ProductionDocketSearcher` in
> `src/features/docket.py`, porting `pro-se-litigation-engine/app/scraper.py`
> (saved searches, runs, change detection, docket printing). **Before
> touching any portal selector, read
> `pro-se-litigation-engine/reference/portal/README.md` and the saved page
> source there. Do not guess element ids, selectors or page behaviour; if it
> is not in those files, stop and ask the owner.** The contract tests drive
> the class through a fake portal: wire the production class to a fake
> transport in the `DOCKET_IMPLEMENTATIONS` builder (see `tests/conftest.py`
> docstring). Follow "Session B, C, ...: Feature" above.

## D: Mail importer (feature)

> Worktree `../oop-mail`, branch `feature/mail`. Implement
> `contracts.MailImporter` as `ProductionMailImporter` in
> `src/features/mail.py`, porting `pro-se-litigation-engine/app/gmail_intake.py`
> (OAuth, search, message to PDF, import). **Do not port
> `_seed_scan_cache_detect`** or any classification: imported files are
> classified later by the classifier, never at import. Contract tests use a
> fake mailbox controller (see `tests/conftest.py` docstring). Never print or
> log tokens or credentials. Follow "Session B, C, ...: Feature" above.

## E: Notifier (feature)

> Worktree `../oop-notify`, branch `feature/notify`. Implement
> `contracts.Notifier` as `ProductionNotifier` in `src/features/notify.py`,
> porting `pro-se-litigation-engine/app/notify.py` (SMTP alerts, encrypted
> stored password, master key). Contract tests use a fake outbox (see
> `tests/conftest.py` docstring); no real email is sent in tests. Never print
> or log passwords or keys. Follow "Session B, C, ...: Feature" above.

## F: UI screens (UI)

> Worktree `../oop-ui`, branch `ui/screens`. Add Tk screens for the
> contracts that exist today and have no screen yet: normalize, classify
> (including a **pause dialog** that shows the `PausePayload` and offers only
> skip / reload / abort, and never continues on its own), proposal review,
> docket searches, mail import. Add contract-complete mocks for each to
> `src/ui/mocks.py` and register them in `tests/conftest.py` so
> `python main.py --mock` runs them. Do not build screens for forms,
> scheduling or setup checks until their contracts merge. Follow
> "Session A: UI" above.

## G: Extra contracts (architect, one at a time)

> Worktree `../oop-architect`, branch `architect/extra-contracts`. Write
> contracts and contract tests for three features the original app has and
> this repo does not: AOC forms / local-rules download
> (`pro-se-litigation-engine/app/forms_scraper.py`), scheduled docket checks
> (the timer in `app/gui.py` `_scheduled_run`), and setup / diagnostics checks
> (`app/setup_check.py`). Add empty implementation tables to
> `tests/conftest.py` so the new tests skip until a feature lands. Do not
> change existing contracts. Follow "Session 0: Architect" above.

## B (rerun): Catalog stack

> Section B above was never executed. Run it as written, starting from
> current `main`: the contracts gained `Case.workspace_path`,
> `files_unsupported` and docket amendments since it was written, and the
> mocks for every catalog interface already exist in `src/ui/mocks.py`
> (`build_mock_catalog`), so read them for the expected behaviour. Register
> `CATALOG_IMPLEMENTATIONS["production"]` next to the existing "mock" entry.

## D2: Integration wiring (production)

> Worktree `../oop-integration`, branch `integration/production-wiring`. You
> are the Integration session. Finish `build_production` in
> `src/container/wiring.py` so `python main.py` runs every production class on
> `main` today: `ProductionNormalizer`, `ProductionDocketSearcher`,
> `ProductionMailImporter` and `ProductionNotifier`, alongside the auth /
> cases / intake already wired.
>
> Constructor facts (read the classes, do not guess):
> `ProductionNormalizer(db_path, authenticator, cases, workspace_root)`;
> `ProductionDocketSearcher(db_path, authenticator, cases, cdp_url=...)`,
> never pass a portal, the Playwright transport is private and built at run
> time; `ProductionMailImporter(db_path, authenticator, cases, token_path=...)`;
> `ProductionNotifier(db_path, authenticator)`, master key from the
> environment through its default provider, never logged or printed.
>
> Constraints:
> - `src/container/` is the only package that may import both `src.ui` and
>   `src.features`. No module-level work at import time.
> - Configuration (database path, workspace root, CDP URL, mail token path)
>   is read in `main.py` or the container only, from CLI flags with defaults
>   under the user's Documents folder. Features and UI never read env or argv.
> - The Notifier has no screen and no slot in `Services` or `MainWindow`. Do
>   not add UI. Add a private decorator in `src/container/` that wraps a
>   `DocketScheduler`, delegates every method, and after `run_due` /
>   `run_now` collects `DocketSearcher.changes` for each id in
>   `ScheduledRun.run_ids` and calls `Notifier.send` when non-empty; a
>   `NotifyError` goes to the application log and never fails the batch.
>   Wire it in `build_production` once a `DocketScheduler` implementation
>   exists; until then leave `scheduler=None` and test the decorator against
>   `MockDocketScheduler` + `MockNotifier`.
> - Services with no production class yet (classifier, review, scheduler,
>   forms, setup) stay `None`; the UI hides their tabs.
> - Add `tests/test_wiring.py`: `build_mock()` has no `None` field;
>   `build_production(tmp_path / "app.db", ...)` constructs without network
>   or browser and returns the four newly wired services as the right
>   contract types.
>
> Done: `python main.py --mock`, `python main.py --db <tmp>` (login works,
> tabs for wired services appear), `python -m pytest` and
> `python tools/validate_boundaries.py` pass; committed on the branch; final
> message lists what is wired, what is still `None`, and any contract change
> you propose (do not make one yourself).

## H: Forms downloader (feature)

> Worktree `../oop-forms`, branch `feature/forms`. Implement
> `contracts.FormsDownloader` as `ProductionFormsDownloader` in
> `src/features/forms.py`, porting
> `pro-se-litigation-engine/app/forms_scraper.py` (listing pagination, detail
> page, PDF discovery, title-to-filename, skip-existing). Read
> `contracts/forms.py`, `tests/test_contract_forms.py` and
> `MockFormsDownloader` / `MockFormsSite` in `src/ui/mocks.py` first.
>
> Constraints:
> - Counties arrive as names from `NC_COUNTIES`; the Drupal taxonomy id table
>   stays private in your module. Unknown county => `UnknownCountyError`
>   before any request, for both listings.
> - Never overwrite a file in `dest_folder`; an existing name is `skipped`. A
>   detail page without a PDF or a failed download goes in `failed` and the
>   run continues; only an unreachable or unparseable listing raises
>   `FormsSiteError`. `stop()` => `FormsAbortedError`.
> - Progress phases `FORMS_PHASE_LISTING` then `FORMS_PHASE_DOCUMENT` with
>   `total` = items listed.
> - Put HTTP behind a private transport so the contract tests can drive the
>   class through a fake site: register `FORMS_IMPLEMENTATIONS["production"]`
>   in `tests/conftest.py` with a builder wiring your class to a fake
>   transport that exposes the `site.publish(...)` / `site.online` surface
>   from the conftest docstring. Keep both the "mock" and "production"
>   entries.
> - Dependency: `requests` (add to `pyproject.toml` with a comment naming this
>   feature). No UI code, no display strings.
>
> Follow "Session B, C, ...: Feature" and the parallel-session rules above.

## I: Docket scheduler (feature)

> Worktree `../oop-schedule`, branch `feature/schedule`. Implement
> `contracts.DocketScheduler` as `ProductionDocketScheduler` in
> `src/features/schedule.py`. The legacy behaviour is the QTimer policy in
> `pro-se-litigation-engine/app/gui.py` (`_scheduled_run`,
> `_restart_schedule_timer`). Read `contracts/schedule.py`,
> `tests/test_contract_schedule.py` and `MockDocketScheduler` in
> `src/ui/mocks.py` first.
>
> Constraints:
> - Constructor `(db_path, authenticator, cases, searcher: DocketSearcher,
>   clock, rng=None)`. Every timestamp comes from `clock.now()` (aware UTC);
>   the production clock is a tiny private class over `datetime.now(UTC)`
>   that the container supplies. Nothing here starts a thread or timer; the
>   caller polls `run_due`.
> - Per-case settings and state in SQLite (same database file). Validate
>   intervals: min >= `MIN_SCHEDULE_INTERVAL_MINUTES`, max >= min, else
>   `InvalidScheduleError` with nothing saved.
> - Batch: every saved search of the case in creation order through
>   `searcher.run(...)`, forwarding `on_progress` / `stop` / `on_captcha`;
>   emit `SCHEDULE_PHASE_SEARCH` ticks (total = search count, current =
>   label). `DocketError` per search => counted failed, batch `PARTIAL`;
>   `SearchAbortedError` => record `ABORTED`, raise `ScheduleAbortedError`.
>   `run_ids` holds only completed runs. Re-arm after every batch; a due case
>   with no searches re-arms silently and returns `None`.
> - Register `SCHEDULE_IMPLEMENTATIONS["production"]` in `tests/conftest.py`:
>   `(auth, cases, ProductionDocketSearcher wired to the fake portal exactly
>   as DOCKET_IMPLEMENTATIONS["production"] does, your scheduler, portal,
>   clock)` with a fake clock exposing `now()` / `advance(minutes)`. Keep both
>   entries.
> - No UI code, no display strings, no notifications (the container does
>   that).
>
> Follow "Session B, C, ...: Feature" and the parallel-session rules above.

## J: Setup checker (feature)

> Worktree `../oop-diagnostics`, branch `feature/diagnostics`. Implement
> `contracts.SetupChecker` as `ProductionSetupChecker` in
> `src/features/diagnostics.py`, porting
> `pro-se-litigation-engine/app/setup_check.py` and the `find_chrome` /
> `cdp_reachable` helpers from `app/scraper.py`. Read
> `contracts/diagnostics.py`, `tests/test_contract_diagnostics.py` and
> `MockSetupChecker` / `MockEnv` in `src/ui/mocks.py` first.
>
> Constraints:
> - Results are machine data only: `CheckId`, `CheckStatus`, `required`,
>   `location`, raw `error`. No sentences. `run_checks` and `diagnostics`
>   take no session and never raise; a database that will not open is a
>   `CheckResult` with `ERROR`, not an exception.
> - One `CheckResult` per `CheckId` in enum order. Documents folder:
>   `NOT_CONFIGURED` when empty, else create if missing, write and remove a
>   probe file, `OK` with the path or `ERROR` with the OSError text. Debug
>   browser: GET `<url>/json/version` with a short timeout => `OK` or
>   `UNREACHABLE`. Tools: `shutil.which` plus the Chrome install paths from
>   the original => `OK` with the path or `MISSING`. Database: open the
>   SQLite file read-only => `OK` with its path or `ERROR`.
> - `diagnostics(max_lines)`: last lines of the application log verbatim,
>   `log_error` with the raw text if unreadable, `frozen_build` from
>   `sys.frozen`, `app_version` from package metadata.
> - Put the probes behind a private environment object so the contract tests
>   can inject a fake: register `DIAGNOSTICS_IMPLEMENTATIONS["production"]`
>   in `tests/conftest.py` with a builder wiring your class to a fake env
>   exposing the `env.install / remove / fail / browser_up / log_path /
>   append_log / break_log` surface from the conftest docstring. Keep both
>   entries. The documents-folder check hits the real file system in both.
> - No UI code, no display strings, no print.
>
> Follow "Session B, C, ...: Feature" and the parallel-session rules above.

## K: Notification settings screen (UI)

> Worktree `../oop-ui-notify`, branch `ui/notify-settings`. Add a Tk settings
> screen for `contracts.Notifier` (SMTP host, port, user, recipients, a
> password field that is never read back, a "Send test" button) and an
> optional `notifier` keyword argument to `MainWindow` and
> `src.container.Services`, like the other services. `MockNotifier` already
> exists; wire it in `build_mock`. Follow "Session A: UI": parse input, one
> interface call per handler, render the result or the exception through
> `src/ui/errors.py` (rows for the notify exceptions exist). `has_password`
> is the only password information shown. Run `python main.py --mock` and
> `python -m pytest` before you finish.
