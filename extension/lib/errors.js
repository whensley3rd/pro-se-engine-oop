// Mirrors contracts/docket.py's exception names so reports read the same.
export class DocketError extends Error {
  constructor(message = "") { super(message); this.name = this.constructor.name; }
}
export class InvalidSearchError extends DocketError {
  constructor(field = "") { super(field); this.field = field; }
}
export class BrowserUnavailableError extends DocketError {}
export class PortalError extends DocketError {}
export class StorageError extends DocketError {}
export class CaptchaUnsolvedError extends DocketError {}
export class SearchAbortedError extends DocketError {
  constructor(printResult = null) { super("search_aborted"); this.printResult = printResult; }
}
export class IncompleteCollectionError extends PortalError {
  constructor(scope, page, reason, { run = null, printResult = null, diagnostics = null } = {}) {
    let detail = "";
    if (diagnostics) {
      const d = diagnostics;
      detail = `:kind=${d.listing_kind}:expected=${d.expected}:actual=${d.actual}:total=${d.total}` +
        `:size=${d.page_size}:unique_cases=${d.unique_cases}:widget_total=${d.widget_total ?? null}` +
        `:pager_total=${d.pager_total ?? null}`;
    }
    super(`incomplete_collection:${scope}:page=${page}:${reason}${detail}`);
    Object.assign(this, { scope, page, reason, run, printResult, diagnostics });
  }
}
// Thrown by the polling helpers when a wait runs out (Playwright's TimeoutError).
export class WaitTimeout extends Error {
  constructor(message = "timeout") { super(message); this.name = "WaitTimeout"; }
}
