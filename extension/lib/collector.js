// Scoped result pagination, ported from src/features/_docket_pagination.py
// (_ScopedPager, _ResultCollector). It never reports a complete collection on a
// count mismatch: every failure becomes a PaginationIssue and the readable
// partial rows are kept.
import { DocketError, WaitTimeout } from "./errors.js";

export class PaginationFailure extends Error {
  constructor(scope, page, reason, diagnostics = null) {
    super(`${scope}:${page}:${reason}`);
    this.issue = { scope, page, reason, diagnostics };
  }
}

/** Navigation and readiness for exactly one results owner ({id, kind}). */
export class ScopedPager {
  constructor(portal, owner, timeoutMs = 15000) {
    this.portal = portal;
    this.owner = owner;
    this.timeoutMs = timeoutMs;
  }

  state() { return this.portal.call("state", this.owner); }

  wait(name, arg) { return this.portal.wait(name, arg, this.timeoutMs, `render_wait_timeout:${this.owner.id}`); }

  async advance(index) {
    await this.portal.checkpoint();
    await this.portal.pause();
    const token = `${this.owner.id}:${index}`;
    const arg = { ...this.owner, target: index, token };
    try {
      if (!(await this.portal.call("nav", arg))) throw new PaginationFailure(this.owner.id, index, "missing_next");
      try { await this.wait("ready", arg); } catch (error) {
        if (error instanceof WaitTimeout) throw new PaginationFailure(this.owner.id, index, "navigation_timeout");
        throw error;
      }
    } catch (error) {
      if (error instanceof DocketError || error instanceof PaginationFailure) throw error;
      throw new PaginationFailure(this.owner.id, index, "navigation_error");
    } finally {
      try { await this.portal.call("clean", token); } catch { /* a closed page must not mask the original error */ }
    }
  }
}

const caseKey = (number) => number.replace(/\s+/g, "").toUpperCase();

/** Exhausts the outer party pages and each party's Cases grid, retaining partial rows. */
export class ResultCollector {
  constructor(portal, { onProgress = () => {}, timeoutMs = 15000 } = {}) {
    this.portal = portal;
    this.onProgress = onProgress;
    this.timeoutMs = timeoutMs;
    this.rows = new Map();
    this.issue = null;
  }

  pager(owner) { return new ScopedPager(this.portal, owner, this.timeoutMs); }

  async collect() {
    let owner = null;
    try {
      await this.portal.checkpoint();
      owner = await this.portal.call("discover");
      if (!owner) throw new PaginationFailure("results", 1, "missing_owner");
      await this.pages(this.pager(owner));
    } catch (error) {
      if (error instanceof PaginationFailure) this.issue = this.issue || error.issue;
      else if (error instanceof DocketError) throw error;
      else this.issue = this.issue || { scope: owner ? owner.id : "results", page: 1, reason: "pagination_error", diagnostics: null };
    }
    await this.portal.checkpoint();
    return { rows: [...this.rows.values()], issue: this.issue };
  }

  remember(items) {
    for (const item of items) {
      const number = item.case_number.trim();
      if (!number) continue;
      const row = {
        ...item, case_number: number,
        data_url: item.data_url ? new URL(item.data_url, "https://portal-nc.tylertech.cloud").href : "",
      };
      const key = caseKey(number);
      const old = this.rows.get(key);
      if (!old || (!old.data_url && row.data_url)) this.rows.set(key, row);
    }
  }

  async pages(pager, expectedTotal = null) {
    let index = 1;
    let total = null;
    try { await pager.wait("settled", pager.owner); } catch (error) {
      if (!(error instanceof WaitTimeout)) throw error; // validate the snapshot below, retaining what has loaded
    }
    for (;;) {
      await this.portal.checkpoint();
      const state = await pager.state();
      // Retain anything readable even when metadata is broken.
      if (pager.owner.kind === "cases") this.remember(state.rows || []);
      else for (const card of state.cards || []) await this.party(pager, card);
      this.onProgress(this.rows.size);
      const currentTotal = state.total;
      const count = state.count ?? 0;
      let size = state.size;
      if (size != null && !Number.isFinite(size)) size = null;
      if (state.busy || !state.exists || state.index !== index || currentTotal == null) {
        throw new PaginationFailure(pager.owner.id, index, "invalid_page_metadata");
      }
      if (total == null) total = currentTotal;
      if (currentTotal !== total || (expectedTotal != null && total !== expectedTotal)) {
        throw new PaginationFailure(pager.owner.id, index, "total_changed");
      }
      // A first page already showing every item needs no size to be exhausted.
      if (total && state.pager && (!size || size < 1) && !(index === 1 && count === total)) {
        throw new PaginationFailure(pager.owner.id, index, "missing_page_size");
      }
      size = size || total || 1;
      const expected = Math.min(size, Math.max(0, total - (index - 1) * size));
      if (count !== expected) {
        throw new PaginationFailure(pager.owner.id, index, "row_count_mismatch", {
          listing_kind: pager.owner.kind, expected, actual: count, total, page_size: size,
          unique_cases: this.rows.size, widget_total: state.widget_total, pager_total: state.pager_total,
        });
      }
      if (index * size >= total) {
        if (state.next) throw new PaginationFailure(pager.owner.id, index, "unexpected_next");
        return;
      }
      await pager.advance(index + 1);
      index += 1;
    }
  }

  async party(outer, card) {
    await this.portal.checkpoint();
    let pager = null;
    try {
      const expected = card.expected;
      if (expected === 0) return;
      if (expected == null || expected < 0) throw new PaginationFailure(card.id, 1, "missing_case_count");
      if (!card.grid) await this.portal.call("expand", card.id);
      // A positive Cases count must not be mistaken for an empty/unbound grid.
      try {
        await outer.wait("cardGrid", { ...outer.owner, card: card.id });
        const fresh = (await outer.state()).cards.find((c) => c.id === card.id);
        pager = this.pager({ id: fresh.grid, kind: "cases" });
        await pager.wait("casesReady", { ...pager.owner, expected });
      } catch (error) {
        if (!(error instanceof WaitTimeout)) throw error;
        if (pager) this.remember((await pager.state()).rows || []);
        throw new PaginationFailure(card.id, 1, "case_grid_timeout");
      }
      await this.pages(pager, expected);
    } catch (error) {
      // Continue independent parties/pages so their readable cases survive.
      if (error instanceof PaginationFailure) this.issue = this.issue || error.issue;
      else throw error;
    }
  }
}
