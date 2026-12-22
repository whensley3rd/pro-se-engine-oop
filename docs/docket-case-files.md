# Dockets and original case files

Latest follow-up: [browser lifecycle recovery and observed partial downloads](docket-download-recovery.md).
The historical verification notes below predate the user's successful local
Consent Order download; current live completeness remains unresolved.

The existing download action now collects the saved search's cases, prints
missing dockets, and independently discovers/downloads original filings and
attachments for each case. Attorney searches retain bar-number input; users
do not enter individual case numbers. The current State control/layout and
all earlier uncommitted pagination/UI/worker work have been retained.

## Contracts and storage

Contracts changed first. `DocketPrintResult` appends a backward-compatible
frozen `FilingDownloadReport` and an existing-docket count. Old five-position
constructors remain valid and default to an unattempted/incomplete filing
report. Filing counts are distinct document counts, separate from dockets and
party listings. Per-document results retain paths, names, sizes, hashes and
errors; discovery issues retain case, scope, page and reason. Incomplete and
cancelled downloads retain their partial report on the exception.

`_docket_files.py` owns validation/persistence. Each case gets one folder,
`<destination>/Case No. <case number>/` (the original engine's tree), holding:

- `Docket/<date> Case No. <case> Docket.pdf` - the printed docket.
- `Case Events/<date> Case No. <case> <event name>.pdf` - original filings.
- `Hearings/Notices & Orders/` - originals from the hearings section.
- `.prose-case-files.json` (manifest) and `.prose-case-files.lock` - the
  case-local manifest records stable document identity, original/saved names
  (relative to the case folder), bytes, SHA-256, MIME type, status and failure
  reason.

`<destination>/Case File Index.csv` is one catalog for all cases. Original
extensions/formats are retained; a name collision gets a ` vNN` suffix
(`... Civil Summons v02.pdf`) so no existing file is overwritten.

Verified entries are reused only after checking size, hash and content.
Missing, failed or corrupt entries are retried from fresh discovery; temporary
download URLs are not persisted. Files are validated before publication,
written to job-owned staging names, fsynced, published without replacement,
then recorded immediately in an atomic manifest update. An OS-released case
lock prevents cooperating jobs from editing one manifest concurrently. Foreign
manifests/locks cause a reported error. Cleanup touches only this job's staging
files/download artifacts. Previous corrupt/user-modified files are preserved.

HTML/login/CAPTCHA/error content, invalid/incomplete PDFs/ZIPs, mismatched
lengths and partial HTTP responses are rejected. Unavailable/restricted files
have their own status. Independent documents/cases continue after individual
failures; unknown discovery/paging cannot produce a complete report.

## Portal evidence and completeness

`_docket_documents.py` uses the legacy scraper's actual
`img[ng-click*="onLaunchDocumentViewerEvent"]` control, Angular binding/event
metadata, ROA event/hearing sections, and observed document anchors. It reads
actual document IDs and URLs at runtime; no document endpoint is synthesized.
It captures the observed popup -> redirect -> embedded PDF/download path with
listeners attached before clicking, plus authenticated direct/redirect requests,
standard embedded viewers and blob sources. It never prints a viewer as an
original. Only popups descended from the clicked page are closed.

Known Kendo widgets are paginated with their own pager, expected raw event
counts, fresh render and requested page checks. ARIA-declared lazy sections
are expanded. Unknown Angular paging, sections that never become ready,
missing stable IDs, metadata mismatches and stalls report incomplete discovery.
These conservative limits are deliberate; the live portal may expose behavior
that requires another observed adapter path.

The legacy scraper explicitly documents the portal's incorrect
`dataSource.total()` (often 1). The shared collector now prefers the owning
pager's rendered range total and retains widget/pager totals in typed mismatch
diagnostics alongside expected/actual raw listings and unique case count.
This addresses the documented failure mode without disabling count checks.
The actual current live mismatch has not been observed in this session.

## Worker and UI

The existing `BackgroundDocketWorker` is reused. Production composition creates
fresh SQLite/auth/case/docket resources inside its worker context; Playwright
is also worker-owned. `main.py` injects the worker. Docket handlers submit
immediately and poll tagged events through Tk `after`; all Tk updates and
human CAPTCHA dialogs stay on the main thread. No competing job executor was
introduced. The mock builder shares its in-memory mock data through the same
worker implementation.

The current download action is labelled **Download dockets + case files**.
Its summary separates discovered/saved/verified/unavailable/failed filings from
dockets. Busy jobs block competing scheduled portal actions and search deletion.
Captured session/case/search IDs prevent later selection changes from retargeting
work. Cancellation, logout and shutdown retain completed files; logout/shutdown
poll for worker cleanup without joining on Tk. Cancellation is cooperative;
an in-flight browser operation must return before its next stop check.

## Verification and open issues

Follow-up: [#15](https://github.com/whensley3rd/pro-se-engine-oop/issues/15) records
the user's confirmed missed Consent Order PDF in 21CVS002048-910 (02/11/2021,
Index # 1). Six inspected case folders held dockets but no originals/JSON
ledgers. Only this one case's available filing is confirmed; availability in
the other five is unknown. The actual download completion/error message remains
an open question; the user is running a search without downloads meanwhile.

The working tree now creates the ledger before discovery, including empty cases,
and persists complete/incomplete/cancelled discovery status and technical issues.
Its document adapter recognizes the supplied availability wording, clickable
ancestors and JavaScript/hash links. A unique single-document event's visible
Index # can provide identity without Angular debug scopes. Advertised controls
that cannot be identified are explicitly incomplete, with count diagnostics.
Ambiguous attachments are not collapsed into a single event document.

Six additional synthetic browser regressions cover parent handlers, JavaScript
links, missing Angular scopes, section changes, advertised-but-unrecognized
controls and ambiguous attachments. They do not establish which variant caused
the actual miss. No original Consent Order has been recovered from the live
portal in this session; #15 stays open until that acceptance is met.

Automated tests use temporary SQLite/files, a separate headless Chrome, synthetic
portal markup and an authenticated loopback HTTP server. A combined test starts
from a bar-number saved search, traverses 15 party listings over 10+5 pages and
inner case pagination, deduplicates to six cases, and saves six dockets plus six
byte-identical original filings. Other tests cover attachment/event pagination,
lazy loading, duplicate links/names, resume/new files, corruption, HTML/expired
links, restricted files, interrupted content, atomic cancellation, partial
discovery, worker terminal events and Tk heartbeat/CAPTCHA/result handling.

Before the #15 follow-up, the full automated run was **742 passed, 1 Tk startup skip**, two existing OCR
dependency deprecation warnings. The skipped bad-login test passed by itself
in a fresh process. Final focused UI/download checks: **59 passed, 1 Tk startup
skip**; that skipped worker-summary case also passed alone in a fresh process.
All 23 document-adapter/storage tests passed. Boundary validation and
`git diff --check` pass. The Tk skips reflect intermittent missing Tcl/Tk theme
files during repeated window startup in the test environment.

The #15 follow-up full run reported **753 passed, 2 Tk startup skips** and the
same two OCR dependency warnings. All 29 document-adapter/storage regressions
passed; the focused filing-contract/worker run passed 51 tests. Boundary
validation and `git diff --check` passed. No current live download result is
claimed, and the pending error-message question remains open.

**Live verification: blocked.** The browser-control surfaces initially exposed
no apps/tabs; native read-only inspection was then stopped by Computer Use
because it could not determine the current Chrome URL confidently enough to
enforce policy. No alternative live browser access was attempted. The running
user application/browser was not closed, restarted or navigated, and no files
were downloaded from the user's portal during this verification. The code is
implemented; live acceptance remains unverified.

GitHub issues remain open for live acceptance:

- [#12 Original filings and attachments](https://github.com/whensley3rd/pro-se-engine-oop/issues/12)
- [#13 Scoped pagination mismatch](https://github.com/whensley3rd/pro-se-engine-oop/issues/13)
- [#14 Worker GUI integration](https://github.com/whensley3rd/pro-se-engine-oop/issues/14)
