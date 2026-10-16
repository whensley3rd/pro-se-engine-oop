# Docket pagination handoff

Historical pagination increment. See [the case-file handoff](docket-case-files.md)
for the subsequent scoped pager-count fix, filing downloads and worker integration.

This increment fixes collection only. The current Docket layout, State
placeholder, and other preexisting uncommitted changes are retained.

`_ResultCollector` in `src/features/_docket_pagination.py` traverses every
outer party page, rediscovers its party cards/grids, and traverses each Cases
grid. `_ScopedPager` resolves each owner's pager and verifies the requested
page plus a fresh render/dataBound event. Identical cases on consecutive
pages are allowed. Counts use raw listings; returned cases are deduplicated
with their detail URLs retained. Missing metadata, grids, navigation, count
mismatches, and timeouts cannot produce a complete collection.

Search runs and PDF downloads use the same collector. On pagination failure
they process the discovered subset before raising the contract's new
`IncompleteCollectionError`. The error carries pagination context and either
the finalized FAILED `SearchRun` or the `DocketPrintResult`. Already stored
cases/PDFs survive. Failed collections do not advance `last_run_at` or create
a complete baseline. Cancellation takes priority over processing partials.

For the separate responsiveness/threading increment:

- Public `DocketSearcher` method signatures remain unchanged.
- The private `_Portal.search(params, on_progress=None, stop=None)` now returns
  `_Collection`, containing rows and an optional `_PaginationIssue`.
- Forward the existing progress/stop/CAPTCHA callbacks to the worker. Pager
  waits poll in 250 ms chunks; pacing also checks cancellation. Time spent in
  the existing human CAPTCHA/challenge hook is excluded from the render timeout.
- UI handlers currently render `IncompleteCollectionError` counts and select
  its failed run. Preserve that behavior when moving completion/error handling
  onto the UI thread.
- This increment does not add background workers or change SQLite/Playwright
  thread ownership. It does not claim to resolve the existing UI freeze.

Automated verification includes local headless Chrome with synthetic portal
markup (no court network traffic), contract tests against mock and production,
UI partial-result rendering, and scheduler failure classification. The 15
party/10+5 regression returned 10 with the original collector before the fix.

Final automated check: `python -B -m pytest -o addopts= -q -rs` reported
668 passed, one Tk startup skip, and two existing OCR dependency deprecation
warnings. All 22 pagination tests passed. The skipped bad-login UI test passed
when rerun alone in a fresh process. Boundary validation and `git diff --check`
also passed.

Live verification remains pending: the browser tool exposes no apps or tabs
for the open user portal session. Saved portal templates informed the nested
grid selectors; the current live outer pager has not been inspected.
