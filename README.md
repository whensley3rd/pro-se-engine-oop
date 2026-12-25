# pro-se-engine-oop

Contract-first rebuild of the pro se litigation engine
(`../pro-se-litigation-engine`): one session owns the UI, one session per
feature, one session wires them together. The sessions never see each
other's code. They share only the abstract base classes in `contracts/`.

The app is a Tk window with login, a shared case picker and one tab per
subsystem: intake (Phase 1), normalize (Phase 0), classify (Phase 3, with
the pause dialog), review (promotion, inventory, decision log), filing (class
folders and class assignment), docket
searches, mail import, the docket schedule, court-form downloads and the
setup checks, plus SMTP notification settings and test delivery and a shared
case-settings editor. Every tab runs against contract-complete mocks
(`python main.py --mock`). All tabs also have production implementations
wired in `python main.py`, including classification and review, scheduling,
forms and setup diagnostics. Scheduled docket changes use the notifier.
The production catalog loads its starter registry and vocabulary from
`data/`; setup diagnostics read the application log selected by `--log`.

## Catalog spec-gate confirmation (#47)

The catalog port in `2876671` preserves the following owner decisions.
Reference provenance is recorded in `REQUIREMENTS.md` (L07, L08, L15, L17);
the reference commits were not independently accessible during this check.
`tests/test_catalog_spec_gate.py` checks the shipped OOP data and behavior:

- Reference `9ca5d3f` / `840b1ca`, owner decisions 2026-10-04:
  `text_doc` is active (`text_export` is deprecated);
  `scheduled_for` and `proceeding_date` are event-date bases; party values
  are lower_snake_case and `party_ref` comparisons are case-insensitive.
  `.msg` routes to `native_export`; its seed definition now says so too.
- `direction` belongs in each applicable type's `fields` as `kind: enum`
  with that type's `enum_values`, not in a global vocabulary dimension.
  The loader supports this; none of the four approved starter types needs
  direction. No correspondence registry types are invented by this check.
- `motion_filed` requires `filed_stamp_anchor`; `motion_draft.author` is
  optional and `motion_draft.motion_type` uses
  `enum_ref: motion_filed.motion_type`. The draft requires `draft_marker`.
- `Doc_Inventory` (`catalog_inventory` in SQLite) and `DocRecord` carry
  `parent_doc_id`. The default confidence threshold is **0.85**.
- Blank forms are excluded from the catalog (reference-only downloads);
  `public_record` and `discovery_production` are folded into content-based
  types, `case_event` is dropped, and W-2 type authoring is deferred to the
  human pause. These are not additional seed types.
- Reference `c30bafc` drafted **15 `issue_tag`** and **10 `custodian`**
  values from the ledger's event sheets. Those counts are present in the
  OOP seed. It has **142 data rows**, plus the header, matching the
  reference baseline reported at `840b1ca`; this is not 142 registry types.

Owner decision 2026-08-15 (`f3096e4`): the first run uses the **730-file
all-PDF tree (728 PDF, 2 CSV)**. The **4,284-file organized tree** is a
second batch with its own `batch_id`. These are recorded corpus counts,
not a measurement or a claim that either tree has been processed here.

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
  classes.py          DocClassRegistry, DocFiling: filing classes, folder tree, class history
  ledger.py           CaseLedger: the Excel master ledger working copy
  recatalog.py        InventoryEditor: previewed, logged, reversible inventory changes
  grouped.py          GroupReview: decide proposals by cluster and subgroup
  audit.py            AuditSampler: random records to check by hand
  projection.py       Projector: named copies by type, date and custodian
  docket.py           DocketSearcher: eCourts saved searches, runs, change detection
  mail.py             MailImporter: mailbox search and import
  notify.py           Notifier: change notifications by email
src/
  ui/                 The Shell. Layout, events, state. No business logic.
    main_window.py    MainWindow(authenticator, cases, intake, normalizer=, classifier=, ..., setup=).start()
    screens/          One module per tab (intake, normalize, classify, review, filing, docket, mail, schedule, forms, setup, notify, settings) + shared base
    pause_dialog.py   The classifier pause: ordered payload; Skip / Reload / Abort, plus draft authoring
    rule_authoring_dialog.py   Rendered PDF selection, draft editing, self-tests, dry-run and activation
    widgets.py        Table, Field and the display formatters shared by screens and dialogs
    errors.py         The only exception -> human text table
    mocks.py          Contract-complete in-memory implementations of every contract
  features/           The Workers. Concrete implementations of contracts/.
    auth.py cases.py            Authenticator (SQLite, PBKDF2) and case registry
    normalize.py intake.py      Phase 0 normalizer; Phase 1 intake (PyMuPDF OCR quality gate)
    registry.py vocabulary.py   Doc-type registry (data/doc_types/*.yaml) and vocabulary (data/vocabulary.csv)
    rules.py rule_authoring.py  Versioned rule library; click-authoring drafts at a pause
    classifier.py proposals.py  Phase 3 classifier (pause on unknown); human promotion, inventory, decision log
    docket*.py schedule.py      Docket searches, background worker, scheduled runs
    mail.py forms.py notify.py diagnostics.py   Gmail import, court forms, SMTP notices, setup checks
    classes.py filing.py        Class table (data/classes.csv); folder tree and class assignment
  testing/mocks.py    In-memory implementations used by --mock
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
  test_document_workflow.py   The document workflow through build_production (see "Document workflow")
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

Requires Python 3.11+ with `tkinter` (included in the standard installers).
`pip install -e .` installs the runtime dependencies listed in `pyproject.toml`
(PyMuPDF, ocrmypdf, py7zr, Pillow, fpdf2, the Google API client, Playwright,
cryptography, requests, PyYAML); `pytest` is the only dev dependency.
Production mode also needs these programs, which pip does not install:

- **Tesseract** (OCR of scanned PDFs and images). Without it, normalizing an
  image or a scanned PDF stops with a tool-unavailable error before anything
  is written; text PDFs and text files do not need it. Setup > Run checks
  reports whether it is found (it is an optional check).
- **Ghostscript** (optional; PDF repair before OCR) and **Chrome** (docket
  searches only).

## Document workflow

The Normalize, Intake, Classify and Review tabs run one case's documents from
originals to a human-approved inventory. Originals are only read; every derived
file goes into the case workspace.

1. **Register and log in** (production mode starts at the login screen), then
   pick or create a case.
2. **Case settings.** Fill all eight template variables (plaintiff, defendant,
   both counsel and firms, judge, case number) and Save. A classifier run will
   not start while any is blank; the run is refused with the names of the
   missing variables.
3. **Normalize.** Choose the source folder and click **Normalize**. Files are
   flattened, archives unzipped, convertible types turned into PDFs and scanned
   PDFs/images OCRed into `<workspace>/<case>/_Intake/02_Normalized`. The
   manifest lists each source's SHA-256, its output and its output SHA-256.
   Identical content is processed once; re-running adds nothing.
4. **Intake.** Point **Originals folder** at the normalized folder (or any
   folder) and click **Run intake**. Each file gets a hash, a medium and an
   OCR-quality status. Files that cannot be read as text are not classified:
   unknown media (for example video) are *deferred*, and PDFs with almost no
   text (below the case's empty-text threshold, default 50 characters) are
   *OCR problems*: a run records them for review and goes on without
   pausing. Imported emails keep their original `.eml` in an
   `_Original_Messages` folder, recorded but not classified a second time.
   Re-running intake over the same tree adds no rows.
5. **Classify.** **Start** a run, then **Step**. When no active rule matches a
   file (or rules conflict, or required fields cannot be extracted) the run
   pauses and shows why. Choose **Skip** (record it as
   `unknown_pending_review`), **Reload** (re-read the registry and rules and
   re-check this file and every file skipped earlier in the run) or **Abort**
   (stop; **Resume** later returns to the same pause, even after a restart).
6. **Rules.** Rules are created only through **Create rule...** at a PDF pause
   (see below). The matching vocabulary and document types are human-authored
   files: `data/doc_types/*.yaml` and `data/vocabulary.csv`, located relative
   to the application, not the working directory. Edit them in a text editor;
   **Reload** applies the changes to the paused run.
7. **Review.** **Proposals** lists what the classifier proposed, matched or not.
   **Promote to inventory** (an unmatched proposal needs a document type) or
   **Reject** with a reason. **Inventory** and **Decision log** show the
   result; nothing reaches the inventory without this step, and every decision
   is logged.

8. **Filing.** The tab lists the filing classes from `data/classes.csv`.
   **Create folders** makes the empty class folder tree inside a folder you
   choose; pick one separate from your originals. To file a document, select a
   class, enter its doc id (shown under Review > Inventory), a reviewer and a
   reason, then **Assign class**. A document has one current class and every
   change is kept in the history. Nothing is classified automatically, and no
   document is copied or moved into the folders.

Everything above is also stored in the SQLite database (`--db`), so a restart
keeps settings, manifest, files, runs, proposals, inventory and the decision log.

### The Excel ledger is the main record

Set **Original ledger** (your workbook) and **Working ledger** (a folder, or an
`.xlsx` path) in Case settings, then use **Ledger > Sync ledger**. The first sync
copies the original to `0__Chronological_Ledger.xlsx` and adds the catalog
sheets; the original is never written, and your event sheets are left as they
are. An original holding drawings, charts, pivot tables, macros or sheet
extensions is refused, because saving would drop them.

Edits you make in the catalog sheets are read back, and the workbook wins when
both sides changed. Edits to `Intake_Batches`, `Runs`, `Rules` and
`Decision_Log` are undone. Close the workbook in Excel
before syncing. Intake, classification, review, recatalog, rule and vocabulary
changes sync automatically when the paths are set; if the workbook cannot be
written, **Ledger > Check** shows how many rows are waiting. The SQLite catalog
tables are a cache that a sync rebuilds from the workbook (rules: from their
YAML files).

### Other catalog tabs

- **Groups** approves or rejects a rule's proposals together, or a chosen subset.
- **Recatalog** previews, applies and undoes changes to inventory rows. Every
  change is logged with the old value; nothing is deleted (`withdrawn` status).
- **Audit** draws random records from each phase and can save them as a CSV.
- **Projection** copies reviewed originals into `by_type`, `by_date` and
  `by_custodian` folders using the name template in Case settings. Originals are
  not moved and nothing is overwritten.
- **Catalog setup** adds or deprecates vocabulary values, and dry-runs, activates
  or retires rules.

A file that is moved or renamed and taken in again keeps its file id.

**Scheduler notifications.** The Schedule tab re-runs saved docket searches on
a random interval; when a batch finds changes, they are emailed through the
settings on the Notifications tab (see below). A missing key or a delivery
failure is logged and does not fail the batch.

**Log diagnostics.** The application writes `debug.log` next to the database
unless `--log` says otherwise. Setup > **Load diagnostics** shows that log's
location and recent lines; Setup > **Run checks** reports Chrome, the debug
browser, Tesseract, Ghostscript, the documents folder and the database.

**Missing operator controls.** The UI cannot do the following:

- Author or edit a rule by typing it (rules are authored by click at a PDF
  pause, or by adding a YAML version file, described below).
- Edit document types (edit the YAML files above).

Automated coverage of this workflow, including restart persistence, is in
`tests/test_document_workflow.py`; OCR paths need Tesseract and are skipped or
asserted as "tool unavailable" where it is not installed.

## Notification settings

Open **Notifications** after logging in; no case selection is required. Enter
the SMTP host, port, user and comma-separated recipients, then **Save settings**.
The password is stored encrypted using `PRO_SE_ENGINE_MASTER_KEY`; set this
environment variable before launching production mode. A blank password keeps
the stored value; **Clear stored password** removes it when saved. Only whether
a password is stored is shown, never the saved password itself.

**Send test** uses the saved settings and displays any delivery error. Scheduled
notification failures are logged without failing a completed search batch.

## Case settings

Select or create a case, then open **Case settings**. Enter all eight template
variables using display-order names (first name, then last name). Blank fields
show examples only; placeholders are never saved as case data. Classification
cannot start while any required variable is empty or whitespace.

The same tab edits the confidence threshold (0–1), three non-negative OCR text
thresholds, the first-pages OCR window (at least 1), the original and working
ledger paths, the workspace folder and the copy name template. **Save settings** persists through the case registry; **Reload
settings** discards unsaved edits. Changing cases loads that case's saved values.
Saving settings does not open either workbook; the Ledger tab does.

## Docket searches and downloads

1. Log in and open **Docket**. At the top, select an existing **Workspace**, or
   enter a name such as **Bannon** and click **New workspace**. Attorney searches
   need no court case number here. Existing case workspaces and their saved
   searches remain available in the same picker.
2. Click **Open debug Chrome**. The app uses
   `--cdp-url`, reuses an answering browser, or starts local Chrome with a
   dedicated profile and the portal page. Complete any sign-in in Chrome.
3. Under **New search**, enter a label and the fields for the selected mode:
   bar number, case number, both party names, or a filing date range. Optional
   filters and tracking fields are alongside the search fields. **Party role**
   is optional and includes Plaintiff, Defendant and Attorney; leave it at
   `(none)` if unneeded. It is a saved tracking label, not a portal search
   filter. Click **Save search**.
4. The app selects the search under **Saved searches**. Click **Run selected
   search**. Solve any CAPTCHA in Chrome when prompted. The completed run
   opens under **Runs**; cases and detected changes have their own panes.
5. Choose a **Downloads folder** with **Browse...**, then click **Download
   dockets + case files**. Each case is saved under
   `<destination>/Case No. <case number>/`: docket PDFs in `Docket/`, original
   filings and attachments in `Case Events/` or `Hearings/Notices & Orders/`,
   retaining their original formats. `Case File Index.csv` is at the destination
   root. Attorney searches collect case numbers automatically from the saved bar
   number.

Existing docket PDFs skip printing while filings are always checked. The
per-case `.prose-case-files.json` manifest records document identity, original
and saved names, size and SHA-256. Reruns verify existing downloads, discover
new links and retry missing/failed/corrupt files without overwriting user files.
Names use event dates and descriptions when available; collisions get a ` vNN`
suffix without overwriting existing files.
Deleting a docket PDF permits a reprint independently of filing downloads.
Downloads process up to three cases at once, each in its own temporary Chrome
tab. Each case retains its completeness checks, staggered parallel HTTP filing
downloads and browser/CAPTCHA fallback. CAPTCHA prompts are shown one at a time;
temporary case tabs close when their case finishes.

Searches and downloads run through the background DocketWorker. Tk handles
progress, CAPTCHA prompts and completion; **Cancel**, logout and window closing
request cooperative cancellation and preserve completed files. An in-flight
browser operation must return before its next stop check. Scheduled portal
actions are blocked while the Docket job owns the browser. While a scheduled
run is active, Docket search/download, browser-open and search-deletion actions
are blocked too, including while the CAPTCHA prompt is open.

Results show separate docket and filing counts, including verified files,
unavailable/restricted files and failures. Incomplete discovery/pagination
retains partial files and cannot report an unqualified successful collection.
The owner has reported successful original downloads in
[issue #12](https://github.com/whensley3rd/pro-se-engine-oop/issues/12#issuecomment-6298072596);
full live acceptance remains pending. Automated browser tests use synthetic
markup, not live-verified selectors. Unsupported paging or missing stable
identity is reported as incomplete. See
[the implementation handoff](docs/docket-case-files.md).

Filing dates are optional for attorney, case-number and party-name searches.
Either bound can be supplied alone; the **Filing date range** mode needs at
least one bound. **Birth date from/to** are optional filters for party-name
and case-number searches; enter the same date in both for an exact birth date.
Dates accept `YYYY-MM-DD` or `MM/DD/YYYY`. An invalid search names the field
that needs attention. Birth-date support is limited to party-name and
case-number modes, which succeeded in the legacy portal tests; attorney
searches with birth dates failed, and date-only mode with birth dates remains
unverified. The portal fields are
`caseCriteria.DOBFrom` and `caseCriteria.DOBTo` (the legacy repository's
`reference/portal/smart_search_form_excerpt.html`, captured 2026-10-04).

Chrome, run and download actions stay visible as the window resizes; the
new-search form and wide result tables scroll independently. Mock mode
simulates Chrome and the portal instead of launching a browser.

## Author a catalog rule at a pause

At an **UNKNOWN** or **INCOMPLETE** PDF pause, choose **Create rule...**.
Select the registry document type and a rule ID. Pick a required-term anchor
class, forbidden term, or registry field, then click a word or drag across
text in the rendered PDF. Page navigation and scrolling retain PDF coordinates.

Review and edit the draft. Field selections generate contextual extractor
regexes and show whether they re-extract the selected value. Save edits, then
explicitly confirm the draft, dry-run it and activate it. Editing or saving a
new version invalidates the click-authoring dry-run prerequisite. Confirmation
records `rule_authored_click` in the existing decision log.

The classifier stays paused throughout. Close the editor and choose **Reload**
to apply active rules to the paused file and previously skipped files.
Closing either dialog never resumes a run. Draft editor state is transient;
confirmed versions remain in the existing case rule library. No fingerprint
anchors are stored, no rule is inferred from outcomes, and originals are read-only.
Rules are stored as YAML, one `<rule_id>.v<n>.yaml` per version, in
`<database name>-rules/<case number>/` beside the database (by default
`Documents/ProSe Engine/app-rules/`). To change a rule by hand, copy its latest
file to the next version number, set `version` to match and `status: draft`,
then dry-run and activate it. The workbook's `Rules` sheet only lists them.

## Gmail mail import setup

`sample.credentials.json` shows the shape of an OAuth client file, using
placeholders only. It cannot authenticate. Create and download a real client
file from Google Cloud Console instead:

1. Create or select a Google Cloud project, then enable the **Gmail API**.
2. Configure the OAuth consent screen (Google Auth Platform): enter the app
   name and support email, choose the intended audience, and add
   `https://www.googleapis.com/auth/gmail.readonly` under **Data Access**.
   While the app is in testing, add each account under **Test users**.
3. Under **Clients**, create an OAuth client with application type **Desktop
   app**. Download its JSON file. Google supplies the `client_id`,
   `client_secret`, `project_id`, auth/token URLs, certificate URL and local
   redirect URI; do not copy values from the sample or commit the downloaded
   file.
4. In the Mail tab, choose the downloaded OAuth client file and click
   **Connect**. The app stores its cached token separately, under the default
   user configuration directory or the path supplied with `--mail-token`.
   Never commit either the client file or the cached token.

Google's verification requirements for public apps using Gmail read-only
access depend on Google's current policies and this app's configuration; they
have not been verified here. Check the current Google Cloud Console guidance
before distributing a shared OAuth client.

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
