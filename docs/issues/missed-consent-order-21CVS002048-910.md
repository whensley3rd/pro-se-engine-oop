# Missed advertised Consent Order PDF: 21CVS002048-910

Parent: #12. Confirmed user-visible filing-download bug; keep this issue open
until the actual original PDF has been downloaded and verified in the portal.

## Observed

- Attorney bar-number search returned Wake Superior Court case 21CVS002048-910.
- Its Case Events explicitly advertises one document: Consent Order / of
  Preliminary Injunction, dated 02/11/2021, Index # 1, with the wording
  “A document is available. Click here to view the document.”
- The docket PDF exists. CaseFiles contains only .prose-case-files.lock;
  no original filing PDF or .prose-case-files.json ledger was saved.
- Read-only folder inspection found six Bannon case folders with six docket
  PDFs, zero original filing files and zero JSON download ledgers. Only the
  above case's available PDF is confirmed by the user; the others were not
  checked for available documents.

The lock file is expected coordination data and is not proof of success,
an active job, or a download failure by itself.

## Diagnosis status

Exact live cause is **not yet confirmed**. The completion/error message from
the download is still an open question. The user is currently running a
search without downloading and will supply that message later; do not treat
that search as a reproduction of the download stage or close the question.

Browser-control inventory exposes no apps/tabs, so live DOM/download inspection
is blocked. The printed local docket lists the Consent Order and Index # 1,
but contains no original-document link annotations. No live verification or
successful recovery of the actual Consent Order is claimed.

## Code gaps addressed in the current working tree

- Discovery assumed a particular icon handler and exposed Angular metadata.
  The adapter now also recognizes the supplied accessibility wording, actual
  clickable ancestors and JavaScript/hash links that must be clicked rather
  than sent as HTTP download URLs.
- A uniquely indexed single-document event can supply fallback identity when
  Angular debug scopes are unavailable. Ambiguous attachments remain incomplete.
- An advertised document without a usable control/identity is reported as
  incomplete with expected/actual counts, rather than a zero-document success.
- The ledger previously was first written after a document outcome. It now
  starts before discovery and retains completed/empty/incomplete/cancelled
  discovery status and issues, even when no document was saved.
- Missing legacy section IDs permit salvage of identifiable document controls
  while retaining an incomplete result; no unscoped pager is navigated.

These are tested code-path fixes, not a verified explanation of this live miss.

## Acceptance

1. Obtain the actual download completion/error message or authorized live DOM
   evidence without disturbing the running app/search/browser.
2. Rerun the attorney saved search's download action when the user is ready.
3. Save the actual original Consent Order PDF under this case's CaseFiles.
   Preserve the existing docket PDF; printing it again does not satisfy this.
4. Verify a valid per-case ledger entry with size/hash and no false complete
   result when discovery/download fails.
5. A rerun reuses that verified filing; the original failure is covered by an
   evidence-based regression fixture. Synthetic markup must remain labelled.

Automated regression fixtures currently cover plausible parent-handler,
JavaScript-link, missing-Angular-scope and changed-section variants around the
user-supplied case text. The fixture is explicitly synthetic, not a live capture.

Final automated checks for this follow-up: 753 passed, 2 intermittent Tk startup
skips (missing Tcl/Tk library files), 2 existing OCR deprecation warnings. All
29 document-adapter/storage regressions passed; filing-contract/worker focused
run: 51 passed. Boundary validation and git diff --check passed. Contracts were
updated first to retain typed discovery diagnostics; mock behavior was updated
consistently. These checks do not resolve the pending live cause/error message
or recover the actual original PDF.
