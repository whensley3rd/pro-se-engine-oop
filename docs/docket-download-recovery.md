# Download recovery follow-up — 2026-10-15

The running user's job was progressing slowly rather than remaining at the
earlier 11-file snapshot. Read-only inspection at 22:49 EDT found 22 case
folders, 21 docket PDFs and 17 original filing PDFs, with one discovery still
running. These are destination-folder totals, not the expected number of cases
or accessible documents for a completed saved-search run. Eighteen manifests
reported document_section_timeout; two others reported navigation/discovery
errors, and one reported a missing section. Two individual document failures
were recorded. Empty folders do not establish that no public document exists.

The previously missed Consent Order in 21CVS002048-910 is now present locally
as a readable four-page original PDF. The initial nine saved originals and
then all eleven in the next snapshot matched their manifest sizes and SHA-256.
This is verification of the user's downloaded files, not live portal operation
by this session. Do not close issue #15 solely on these partial observations.

## Narrow browser lifecycle fixes

- CAPTCHA inspection retries a destroyed navigation context at most twice,
  waiting for DOMContentLoaded and rechecking the actual human CAPTCHA gate.
  Closed browsers and unrelated errors are not suppressed.
- A case goto interrupted by another navigation retries the collected case
  URL once after waiting and checking the CAPTCHA gate. It never accepts an
  unrelated redirect as a successful case navigation.
- If Chrome evicts a captured PDF response body, or its document popup closes
  while the source case page remains open, the downloader requests the actual
  observed response URL once through the authenticated context. Existing HTTP,
  HTML/login, PDF integrity and atomic manifest validation still apply. A
  closed source page is not reopened. No guessed endpoint is used.

No public contract, worker architecture, UI layout, State control, naming or
user data migration was changed. All earlier uncommitted changes remain.

## Verification and remaining limitation

The affected parsing/document test files contain 57 tests; all passed across
targeted runs. The multi-case attorney regression initially exposed an early
popup-close response failure, then passed with the response recovery. A new
closed-source test verifies the existing incomplete discovery report rather
than treating browser closure as a successful or retried document. Other new
tests cover bounded retries, real human gating, authenticated byte-identical
refetch, expired links, HTML login responses and unrelated transport failures.
Only affected tests were run; no unrelated full suite.

Browser-control inventory still exposes no apps/tabs. No live DOM or portal
download was inspected, and no portal selector/readiness check was changed.
The recurring #case-events readiness timeout remains unresolved; collection
must remain incomplete until supported by actual portal evidence. WAF failures
are still reported and no challenge is bypassed.

The running app/browser was not restarted, closed, navigated or attached to.
Tests used a separate headless browser and authenticated loopback HTTP server.
These source changes apply on the next app launch, not to the already running
Python process. Completed originals and manifests were not modified.
