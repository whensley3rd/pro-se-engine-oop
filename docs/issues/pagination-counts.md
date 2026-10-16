Attorney searches reported incomplete_collection:Grid:page=1:row_count_mismatch,
preserved six unique cases, and did not finish outer party pagination.

Distinguish outer party listings, inner case rows, DOM representations, and unique
cases. Capture scoped expected/actual counts, page index/size, pager total and
Kendo dataSource total in diagnostics. Do not relax completeness checks to report
success. The legacy scraper documents dataSource.total() returning 1 while the
rendered pager contains the real count; verify this using scoped metadata rather
than a global body-text total.

Regression coverage must include multiple outer/inner pages, ten party listings
with only six unique cases, stale Kendo totals, duplicate cases, and a real
count mismatch that remains incomplete while preserving partial results.

Current live verification is blocked by Computer Use URL verification; record
that limitation separately from automated results.

Implemented in the working tree: prefer the scoped rendered pager range total
over the documented unreliable Kendo widget total. Preserve both totals plus
expected/actual raw listings, listing kind, page size and unique case count in
typed diagnostics. Keep completeness checks, partial salvage and deduplication.
The same collector feeds search runs and docket/original filing downloads.

Automated regression passes for 15 party listings over 10+5 pages, inner pages,
10 listings/6 unique cases, stale widget total=1, true count mismatch, stalls,
cancellation and retained detail URLs. Latest full suite: 742 passed, 1 Tk
startup skip (passed in isolation); boundary validation and diff check pass.

Remain open for live confirmation of the actual reported portal response. The
legacy evidence explains the addressed failure mode; the current live session
was not inspectable and its exact mismatch is not claimed as verified.
