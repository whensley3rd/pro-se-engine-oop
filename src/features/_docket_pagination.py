"""Scoped portal pagination. No browser connection or storage ownership here."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urljoin

from contracts import DocketError, IncompleteCollectionError, PaginationDiagnostics


@dataclass(frozen=True)
class _ResultRow:
    case_number: str
    data_url: str
    style: str = ""
    filed_date: str = ""
    case_type: str = ""
    status: str = ""
    location: str = ""


@dataclass(frozen=True)
class _PaginationIssue:
    scope: str
    page: int
    reason: str
    diagnostics: PaginationDiagnostics | None = None

    def exception(self, **summary: Any) -> IncompleteCollectionError:
        return IncompleteCollectionError(self.scope, self.page, self.reason, diagnostics=self.diagnostics, **summary)


@dataclass(frozen=True)
class _Collection:
    rows: tuple[_ResultRow, ...] = ()
    issue: _PaginationIssue | None = None

    @property
    def case_numbers(self) -> tuple[str, ...]:
        return tuple(row.case_number for row in self.rows)


# Use an owner's widget/pager, never a document-wide pager or body-text total.
# ListView pagers can be siblings: accept those only when their dataSource is
# identical. The DOM fallback accepts only pagers inside the owner, excluding
# nested party cards and nested grids.
_DOM = r"""
const root = document.getElementById(arg.id);
const inner = 'div[id^="CaseResultsGrid_"]';
const jq = window.jQuery;
const widgets = root && jq ? jq(root).data() : {};
const widget = widgets.kendoGrid || widgets.kendoListView;
const ds = widget && widget.dataSource;
const owned = el => root && root.contains(el) &&
    (arg.kind === 'parties' ? !el.closest(inner) && !el.closest('.party-card') :
     (!el.closest(inner) || el.closest(inner) === root));
let pager = widget && widget.pager && widget.pager.element && widget.pager.element[0];
if (!pager && ds && jq) {
    const matches = Array.from(document.querySelectorAll('.k-pager-wrap')).filter(el => {
        const p = jq(el).data('kendoPager');
        return p && p.dataSource === ds;
    });
    if (matches.length === 1) pager = matches[0];
}
if (!pager && root) {
    const matches = Array.from(root.querySelectorAll('.k-pager-wrap')).filter(owned);
    if (matches.length === 1) pager = matches[0];
}
const cards = root ? Array.from(root.querySelectorAll('.party-card')) : [];
const links = root ? Array.from(root.querySelectorAll('a.caseLink')).filter(owned) : [];
const rows = links.map(a => {
    const row = a.closest('tr');
    const cell = cls => { const c = row && row.querySelector('td.' + cls); return c ? c.innerText.trim() : ''; };
    const style = row && row.querySelector('.big-search-type');
    return {case_number: a.textContent.trim(), data_url: a.getAttribute('data-url') || '',
        style: style ? (style.getAttribute('title') || style.innerText.trim()) : '',
        filed_date: cell('party-case-filedate'), case_type: cell('party-case-type'),
        status: cell('party-case-status'), location: cell('party-case-location')};
});
const info = pager && pager.querySelector('.k-pager-info');
const range = info && info.textContent.replace(/,/g, '').match(/(\d+)\s*[-–]\s*(\d+)\s+of\s+(\d+)/i);
const selected = pager && pager.querySelector('.k-pager-numbers .k-state-selected, .k-pager-numbers .k-selected, [aria-current="page"]');
const sizeInput = pager && pager.querySelector('.k-pager-sizes select');
const next = pager && pager.querySelector('[title="Go to the next page"], [aria-label="Go to the next page"]');
const enabled = !!next && !next.matches('.k-state-disabled, .k-disabled, [aria-disabled="true"], [disabled]');
const count = arg.kind === 'parties' ? cards.length :
    (arg.kind === 'documents' && ds ? ds.view().length : rows.length);
const selectedIndex = selected ? Number(selected.getAttribute('data-page') || selected.textContent.trim()) : null;
const rangeSize = range ? (selectedIndex > 1 ? (Number(range[1]) - 1) / (selectedIndex - 1) :
    Number(range[2]) - Number(range[1]) + 1) : null;
// The portal's party list widget can answer pageSize() with nothing (NaN).
const dsSize = ds ? Number(ds.pageSize()) : NaN;
const size = Number.isFinite(dsSize) && dsSize >= 1 ? dsSize : (sizeInput ? Number(sizeInput.value) : rangeSize);
const index = selectedIndex || (ds ? Number(ds.page() || 1) :
    (range && size ? Math.floor((Number(range[1]) - 1) / size) + 1 : null));
// This portal's dataSource.total() can be 1 despite a correct rendered pager.
// Read only this owner's pager; retain both values for mismatch diagnostics.
const widget_total = ds ? Number(ds.total()) : null;
const pager_total = range ? Number(range[3]) : null;
const total = pager_total !== null ? pager_total : widget_total;
const busy = !!(ds && (ds._requestInProgress || ds._pending)) || !!(root && root.getAttribute('aria-busy') === 'true') ||
    !!(root && Array.from(root.querySelectorAll('.k-loading-mask')).some(el => owned(el) && el.getClientRects().length));
const state = {exists: !!root, index: index || (!pager ? 1 : null), size,
    total, widget_total, pager_total, count, next: enabled, pager: !!pager, busy, rows,
    cards: cards.map(c => {
        const label = c.querySelector('.party-card-row[data-ctype="case"]');
        const gid = c.id.replace(/^grid_/, 'CaseResultsGrid_');
        const grid = c.querySelector(inner) || document.getElementById(gid);
        return {id: c.id, expected: label ? Number(label.getAttribute('data-count')) : null,
            grid: grid && root.contains(grid) ? grid.id : null};
    })};
"""

_STATE_JS = "(arg) => {" + _DOM + "return state;}"

_SETTLED_JS = "(arg) => {" + _DOM + """
    if (state.busy) return false;
    if (state.total === null || !state.size) return true;
    return state.count === Math.min(state.size, state.total);
}"""

_DISCOVER_JS = """() => {
    let root = document.getElementById('Grid');
    if (!root) {
        const candidates = Array.from(document.querySelectorAll('.k-grid, .k-listview'))
            .filter(g => !g.closest('.party-card') && !g.id.startsWith('CaseResultsGrid_') &&
                g.querySelector('a.caseLink, .party-card'));
        if (candidates.length === 1 && candidates[0].id) root = candidates[0];
    }
    if (!root) return null;
    const data = window.jQuery ? jQuery(root).data() : {};
    return {id: root.id, kind: root.querySelector('.party-card') || data.kendoListView ? 'parties' : 'cases'};
}"""

_EXPAND_JS = """(id) => {
    const card = document.getElementById(id);
    const label = card && card.querySelector('.party-card-row[data-ctype="case"]');
    if (label) { label.click(); return true; }
    return false;
}"""

_NAV_JS = "(arg) => {" + _DOM + r"""
    if (!root || !enabled) return false;
    const watches = window.__proSePagerWatches ||= {};
    const watch = {fresh: false};
    // An active-page label change alone is insufficient. Observe only result
    // content; identical data on successive pages is valid after a fresh render.
    const relevant = node => {
        const el = node.nodeType === 1 ? node : node.parentElement;
        if (!el || el.closest('.k-pager-wrap')) return false;
        if (el.id === arg.id) return true;
        if (arg.kind === 'parties')
            return root.contains(el) && (el.matches('.party-card') || !!el.querySelector('.party-card'));
        if (arg.kind === 'documents') return root.contains(el);
        return owned(el) && (el.matches('tr, a.caseLink, tbody') || !!el.closest('tr') || !!el.querySelector('a.caseLink'));
    };
    const observer = new MutationObserver(records => {
        if (records.some(r => (relevant(r.target) && r.type === 'characterData') ||
            Array.from(r.addedNodes).some(relevant) || Array.from(r.removedNodes).some(relevant))) watch.fresh = true;
    });
    observer.observe(root.parentElement || root, {subtree: true, childList: true, characterData: true});
    const bound = () => { watch.fresh = true; };
    if (widget && widget.bind) widget.bind('dataBound', bound);
    watch.cleanup = () => { observer.disconnect(); if (widget && widget.unbind) widget.unbind('dataBound', bound); };
    watches[arg.token] = watch;
    next.click();
    return true;
}"""

_READY_JS = "(arg) => {" + _DOM + """
    const watch = (window.__proSePagerWatches || {})[arg.token];
    const expected = state.size && state.total !== null ? Math.min(state.size, Math.max(0, state.total - (arg.target - 1) * state.size)) : null;
    return !!watch && watch.fresh && !state.busy && state.index === arg.target &&
        (expected === null ? state.count > 0 : state.count === expected);
}"""

_CLEAN_JS = """(token) => {
    const watches = window.__proSePagerWatches || {};
    if (watches[token]) { watches[token].cleanup(); delete watches[token]; }
}"""


class _ScopedPager:
    """Navigation and readiness for exactly one results owner."""

    def __init__(self, page: Any, owner: dict, checkpoint: Callable, pace: Callable,
                 timeout_error: type[Exception], timeout_ms: int = 15_000):
        self.page = page
        self.owner = owner
        self.checkpoint = checkpoint
        self.pace = pace
        self.timeout_error = timeout_error
        self.timeout_ms = timeout_ms

    def state(self) -> dict:
        return self.page.evaluate(_STATE_JS, self.owner)

    def wait(self, expression: str, arg: dict) -> None:
        deadline = time.monotonic() + self.timeout_ms / 1000
        while True:
            checkpoint_started = time.monotonic()
            self.checkpoint()
            # Human CAPTCHA/silent-challenge handling has its own lifecycle;
            # waiting for the human must not spend the pager's render budget.
            deadline += time.monotonic() - checkpoint_started
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                # Playwright's TimeoutError requires a message argument.
                raise self.timeout_error(f"render_wait_timeout:{self.owner.get('id')}")
            try:
                self.page.wait_for_function(expression, arg=arg, timeout=min(250, remaining))
                self.checkpoint()
                return
            except self.timeout_error:
                if time.monotonic() >= deadline:
                    raise

    def advance(self, index: int) -> None:
        self.checkpoint()
        self.pace()
        token = f"{self.owner['id']}:{index}"
        arg = dict(self.owner, target=index, token=token)
        try:
            if not self.page.evaluate(_NAV_JS, arg):
                raise _PaginationFailure(self.owner['id'], index, "missing_next")
            try:
                self.wait(_READY_JS, arg)
            except self.timeout_error as exc:
                raise _PaginationFailure(self.owner['id'], index, "navigation_timeout") from exc
        except (DocketError, _PaginationFailure):
            raise
        except Exception as exc:
            raise _PaginationFailure(self.owner['id'], index, "navigation_error") from exc
        finally:
            try:
                self.page.evaluate(_CLEAN_JS, token)
            except Exception:
                pass  # a closed page must not mask cancellation/the original error


class _PaginationFailure(Exception):
    def __init__(self, scope: str, page: int, reason: str, diagnostics=None):
        self.issue = _PaginationIssue(scope, page, reason, diagnostics)
        super().__init__(scope, page, reason)


class _ResultCollector:
    """Exhaust outer party pages and each page's case grids, retaining partials."""

    def __init__(self, page: Any, host: str, checkpoint: Callable, pace: Callable,
                 progress: Callable, timeout_error: type[Exception], timeout_ms: int = 15_000):
        self.page = page
        self.host = host
        self.checkpoint = checkpoint
        self.pace = pace
        self.progress = progress
        self.timeout_error = timeout_error
        self.timeout_ms = timeout_ms
        self.rows: dict[str, _ResultRow] = {}
        self.issue: _PaginationIssue | None = None

    def _pager(self, owner: dict) -> _ScopedPager:
        return _ScopedPager(self.page, owner, self.checkpoint, self.pace, self.timeout_error, self.timeout_ms)

    def collect(self) -> _Collection:
        owner = None
        try:
            self.checkpoint()
            owner = self.page.evaluate(_DISCOVER_JS)
            if not owner:
                raise _PaginationFailure("results", 1, "missing_owner")
            self._pages(self._pager(owner))
        except _PaginationFailure as exc:
            self.issue = self.issue or exc.issue
        except DocketError:
            raise
        except Exception:
            self.issue = self.issue or _PaginationIssue(owner["id"] if owner else "results", 1, "pagination_error")
        self.checkpoint()
        return _Collection(tuple(self.rows.values()), self.issue)

    def _remember(self, items: list[dict]) -> None:
        for item in items:
            number = item["case_number"].strip()
            if not number:
                continue
            row = _ResultRow(**dict(item, case_number=number, data_url=urljoin(self.host, item["data_url"]) if item["data_url"] else ""))
            key = "".join(number.split()).upper()
            if key not in self.rows or not self.rows[key].data_url and row.data_url:
                self.rows[key] = row

    def _pages(self, pager: _ScopedPager, expected_total: int | None = None) -> None:
        index = 1
        total = None
        try:
            pager.wait(_SETTLED_JS, pager.owner)
        except self.timeout_error:
            pass  # validate the snapshot below, retaining whatever has loaded
        while True:
            self.checkpoint()
            state = pager.state()
            # Retain anything readable even when metadata is broken.
            if pager.owner["kind"] == "cases":
                self._remember(state.get("rows", []))
            else:
                for card in state.get("cards", []):
                    self._party(pager, card)
            self.progress(len(self.rows))
            current_total = state.get("total")
            count = state.get("count", 0)
            size = state.get("size")
            if size is not None and not math.isfinite(size):
                size = None  # NaN passes `not size or size < 1`; treat it as missing
            if state.get("busy") or not state.get("exists") or state.get("index") != index or current_total is None:
                raise _PaginationFailure(pager.owner["id"], index, "invalid_page_metadata")
            if total is None:
                total = current_total
            if current_total != total or expected_total is not None and total != expected_total:
                raise _PaginationFailure(pager.owner["id"], index, "total_changed")
            # A first page already showing every item needs no size to be exhausted.
            if total and state.get("pager") and (not size or size < 1) and not (index == 1 and count == total):
                raise _PaginationFailure(pager.owner["id"], index, "missing_page_size")
            size = size or total or 1
            expected = min(size, max(0, total - (index - 1) * size))
            if count != expected:
                diagnostics = PaginationDiagnostics(pager.owner["kind"], expected, count, total, size,
                    len(self.rows), state.get("widget_total"), state.get("pager_total"), index)
                raise _PaginationFailure(pager.owner["id"], index, "row_count_mismatch", diagnostics)
            if index * size >= total:
                if state.get("next"):
                    raise _PaginationFailure(pager.owner["id"], index, "unexpected_next")
                return
            pager.advance(index + 1)
            index += 1

    def _party(self, outer: _ScopedPager, card: dict) -> None:
        self.checkpoint()
        pager = None
        try:
            expected = card.get("expected")
            if expected == 0:
                return
            if expected is None or expected < 0:
                raise _PaginationFailure(card["id"], 1, "missing_case_count")
            if not card.get("grid"):
                self.page.evaluate(_EXPAND_JS, card["id"])
            # A positive Cases count must not be mistaken for an empty/unbound grid.
            expression = "(arg) => {" + _DOM + """
                const card = state.cards.find(c => c.id === arg.card);
                return card && card.grid;
            }"""
            try:
                outer.wait(expression, dict(outer.owner, card=card["id"]))
                fresh = next(c for c in outer.state()["cards"] if c["id"] == card["id"])
                pager = self._pager({"id": fresh["grid"], "kind": "cases"})
                ready = "(arg) => {" + _DOM + "return !state.busy && state.total === arg.expected && state.count === Math.min(state.size || arg.expected, arg.expected); }"
                pager.wait(ready, dict(pager.owner, expected=expected))
            except self.timeout_error as exc:
                if pager:
                    self._remember(pager.state().get("rows", []))
                raise _PaginationFailure(card["id"], 1, "case_grid_timeout") from exc
            self._pages(pager, expected)
        except _PaginationFailure as exc:
            # Continue independent parties/pages so their readable cases survive.
            self.issue = self.issue or exc.issue
