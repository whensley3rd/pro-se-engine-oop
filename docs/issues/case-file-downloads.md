Attorney bar-number searches currently print only the Register of Actions.
The requested outcome includes the original filing documents and attachments
for every matching case, without entering individual case numbers.

Acceptance:
- Use the shared outer-party/inner-case collector and existing DocketWorker.
- Discover event/hearing documents, attachments, pagination and lazy sections.
- Capture authenticated original files through direct, popup, viewer and redirect
  paths. Never substitute a printed docket/viewer for an original document.
- Keep docket paths; store filings in Cases/CaseNo<case>/CaseFiles.
- Durable per-case manifest: stable identity, original/saved filenames, size,
  SHA-256, status. Verify files on retry; rediscover expiring links.
- Independent docket/document resume, atomic saves, no overwrites, partial success
  retained on error/cancellation, restricted files reported separately.
- Backward-compatible filing report on DocketPrintResult, including incomplete
  error results; GUI/worker summaries retain the filing counts.
- Existing download action downloads dockets and filings without a layout redesign.

Evidence: legacy scraper contains the Angular document-icon selector and observed
popup -> DisplayDoc -> Embedded PDF redirect behavior. Live inspection is currently
blocked because Computer Use cannot reliably determine Chrome's current URL.
Selectors must not be guessed or represented as live-verified.

Preserve all uncommitted pagination, worker, UI, and State work. Do not restart or
interfere with the user's running application/browser.

Implementation status (uncommitted working tree): contracts/report, original
document discovery/capture, atomic per-case manifests, independent resume,
shared pagination and existing worker/GUI integration are implemented. Original
downloads are never substituted with a printed viewer. Unknown discovery/paging,
missing stable identity and HTTP/download failures qualify the result as incomplete.

Automated verification: 742 passed, 1 intermittent Tk startup skip; the skipped
test passed in isolation. Final focused UI/download checks: 59 passed and 1 Tk
startup skip, also passed in isolation. Boundaries and git diff --check pass.
The synthetic authenticated browser test saved 6 dockets plus 6 byte-identical
original filings from 15 party listings over 10+5 pages with inner pagination.
Tests also cover attachments/event pagination/lazy sections, resume/new/corrupt
files, duplicate names/links, expired links, HTML, interrupted responses,
restrictions, cancellation, partial discovery and worker/GUI filing summaries.

Remain open for live acceptance. Computer Use rejected read-only portal inspection
because it could not reliably identify Chrome's URL. No bypass was attempted;
no live verification or actual user-portal downloads are claimed. Current live
viewer/binding/paging behavior may need an evidence-based adapter adjustment.
Detailed handoff: docs/docket-case-files.md.
