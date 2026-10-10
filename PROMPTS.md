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
