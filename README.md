# pro-se-engine-oop

Contract-first rebuild of the pro se litigation engine
(`../pro-se-litigation-engine`): one session owns the UI, one session per
feature, one session wires them together. The sessions never see each
other's code. They share only the abstract base classes in `contracts/`.

The app is a Tk window with login, a shared case picker and one tab per
subsystem: intake (Phase 1), normalize (Phase 0), classify (Phase 3, with
the pause dialog), review (promotion, inventory, decision log), docket
searches, mail import, the docket schedule, court-form downloads and the
setup checks. Every tab runs against contract-complete mocks
(`python main.py --mock`). All tabs also have production implementations
wired in `python main.py`, including classification and review, scheduling,
forms and setup diagnostics. Scheduled docket changes use the notifier.
The production catalog loads its starter registry and vocabulary from
`data/`; setup diagnostics read the application log selected by `--log`.

## Layout

```
contracts/            The Contract. ABCs, frozen dataclasses, exceptions. One module per feature.
  errors.py           AppError, StorageError
  auth.py             UserAuthenticator, User, Session
  vocab.py            Controlled-vocabulary enums (Medium, SourceContext, MatchStatus, ...)
  progress.py         Progress tick + ProgressCallback / StopCheck for long-running methods
  cases.py            CaseRegistry: case workspaces, the eight template variables, thresholds
  normalize.py        Normalizer: Phase 0 flatten / unzip / convert / OCR + manifest
  intake.py           FileIntake: Phase 1 File_Inventory + Phase 2 routing
  registry.py         DocTypeRegistry, Vocabulary: layers 1-2, human-authored
  rules.py            RuleLibrary: layer 3, versioned rules, dry-run, activate, retire
  classifier.py       Classifier: Phase 3, pause-on-unknown, proposals only
  proposals.py        ProposalReview: human-gated promotion, Doc_Inventory, Decision_Log
  docket.py           DocketSearcher: eCourts saved searches, runs, change detection
  mail.py             MailImporter: mailbox search and import
  notify.py           Notifier: change notifications by email
src/
  ui/                 The Shell. Layout, events, state. No business logic.
    main_window.py    MainWindow(authenticator, cases, intake, normalizer=, classifier=, ..., setup=).start()
    screens/          One module per tab (intake, normalize, classify, review, docket, mail, schedule, forms, setup) + shared base
    pause_dialog.py   The classifier pause: payload in SCANNER section 3 order; Skip / Reload / Abort only
    widgets.py        Table, Field and the display formatters shared by screens and dialogs
    errors.py         The only exception -> human text table
    mocks.py          Contract-complete in-memory implementations of every contract
  features/           The Workers. Concrete implementations of contracts/.
    auth.py           ProductionAuthenticator (SQLite, PBKDF2)
    cases.py          ProductionCaseRegistry (SQLite)
    intake.py         ProductionFileIntake (SQLite, PyMuPDF OCR gate)
  container/          The Wire-Up. The only package importing both ui and features.
    wiring.py         build_mock(), build_production(db_path, workspace_root=, cdp_url=, token_path=)
    notifying.py      _NotifyingScheduler: wraps a DocketScheduler and emails a batch's changes via the Notifier
main.py               Entry point. python main.py [--mock] [--db ...] [--workspace ...] [--cdp-url ...] [--mail-token ...] [--log ...]
tools/
  validate_boundaries.py   Import-boundary linter, also run by pytest
tests/
  conftest.py              One implementation table per feature; every test runs per implementation
  catalog_helpers.py       Shared setup for the cataloging contract tests
  test_contract_<feature>.py   Contract tests, one file per contracts module
  test_ui.py               Parsing, error text, window smoke tests
  test_wiring.py           The two builders and the notifying scheduler decorator
  test_boundaries.py       Runs the linter
PROMPTS.md            Prompts for each session type
CLAUDE.md             Rules every session gets automatically
```

Contract tests for a feature with no registered implementation *skip*
rather than fail, so the suite stays green while feature sessions work.
Features that talk to the outside world (portal, mailbox, SMTP) are
contract-tested through a small controller object the test table's builder
returns; see the docstring in `tests/conftest.py`.

## Run

```
python main.py --mock     # in-memory services, log in with demo / demo1234
python main.py            # SQLite under ~/Documents/ProSe Engine, register a user first
python main.py --db x.db  # ... or elsewhere; see --help for --workspace, --cdp-url, --mail-token, --log
python -m pytest          # contracts x every registered implementation, UI, wiring, linter
python tools/validate_boundaries.py
```

Requires Python 3.11+ with `tkinter` (included in the standard installers)
and `pymupdf` (`pip install -e .`), which file intake uses for the OCR
quality gate. `pytest` is the only dev dependency.

## How the pattern works

1. **Contract first.** The architect session writes `contracts/` and the
   contract tests. Nothing else exists yet.
2. **UI in parallel.** The UI session receives feature objects through the
   `MainWindow` constructor and codes only against the ABCs. It ships its own
   mocks so the window runs on day one.
3. **Features in parallel.** Each feature session implements one ABC. It must
   pass the same contract tests the mock passes, which proves it is a
   drop-in replacement.
4. **Wire-up.** The integration session builds the objects in
   `src/container/` and injects them. `main.py` is the only place the UI and
   the features meet.

## Rules

- The UI never does work: no SQL, HTTP, file I/O or computation.
- Features never format for display: raw dataclasses or `contracts` exceptions only.
- Every public class in `src/features/` subclasses a `contracts` ABC. Private
  helpers (functions or classes) are fine.
- No module-level logic that does work at import time. Construction happens
  in the container.
- Change the contract first. A session that needs a new parameter edits
  `contracts/`, not its own signature.
- Timestamps are timezone-aware UTC.

The first four are enforced by `tools/validate_boundaries.py` where a static
check can; the rest are review criteria. See `CLAUDE.md` for the version the
sessions read.

## Adding a feature

1. Architect: add `contracts/<feature>.py`, re-export from
   `contracts/__init__.py`, write `tests/test_contract_<feature>.py`.
2. UI: add a mock in `src/ui/mocks.py`, add the widget flow, add the
   exception rows to `src/ui/errors.py`.
3. Feature: implement in `src/features/<feature>.py`, register in
   `tests/conftest.py`.
4. Integration: construct it in `src/container/wiring.py`, inject it in
   `MainWindow`.

## Design notes

- Every feature method takes the caller's `Session` and implementations take
  a `UserAuthenticator` so that session validation has one owner. A feature
  never looks inside a `Session`; it asks the authenticator. Case-scoped
  features also take a `CaseRegistry` and raise `CaseNotFoundError` through it.
- Controlled vocabularies: dimensions fixed by the specs are enums in
  `contracts/vocab.py`; dimensions a human extends at runtime (`doc_type`,
  `custodian`, `issue_tag`, ...) are strings validated by `Vocabulary`.
- Phase 1 rows (`FileRecord`) carry no `doc_type`, and `Classifier` has no
  method that writes the inventory. Lesson L14 is enforced by the type
  surface, not by review.
- `Session` is opaque to the UI by contract. The UI stores it and passes it
  back, nothing more.
- Password hashing is stdlib PBKDF2-HMAC-SHA256 with a per-user salt. Swap
  the `_hash` helper for argon2 if you add the dependency.
