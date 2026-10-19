import test from "node:test";
import assert from "node:assert/strict";

import { ResultCollector } from "../lib/collector.js";
import { WaitTimeout } from "../lib/errors.js";

const row = (n) => ({ case_number: n, data_url: `/Portal/Case/${n}`, style: `S${n}`, filed_date: "", case_type: "", status: "", location: "Wake" });

// A scripted portal: `grids[id]` is a list of pages; `nav` moves that grid to the next page.
function fakePortal(grids, { owner = { id: "Grid", kind: "cases" }, cards = {} } = {}) {
  const at = Object.fromEntries(Object.keys(grids).map((id) => [id, 0]));
  const stateOf = (id) => {
    const g = grids[id];
    const page = g.pages[at[id]];
    return {
      exists: true, index: at[id] + 1, size: g.size, total: g.total, widget_total: g.total, pager_total: g.total,
      count: page.length, next: at[id] < g.pages.length - 1, pager: true, busy: false, rows: page,
      cards: cards[id] || [],
    };
  };
  const portal = {
    pauses: 0,
    async checkpoint() {}, async pause() { portal.pauses += 1; },
    async call(name, arg) {
      switch (name) {
        case "discover": return owner;
        case "state": return stateOf(arg.id);
        case "nav": if (at[arg.id] >= grids[arg.id].pages.length - 1) return false; at[arg.id] += 1; return true;
        case "clean": return true;
        case "expand": return true;
        default: throw new Error(`unscripted ${name}`);
      }
    },
    // Like the real wait(): resolve with a truthy value, or time out.
    async wait(name, arg) {
      const value =
        name === "settled" ? true :
        name === "ready" ? stateOf(arg.id).index === arg.target :
        name === "cardGrid" ? (stateOf(arg.id).cards.find((c) => c.id === arg.card) || {}).grid :
        name === "casesReady" ? stateOf(arg.id).count === Math.min(arg.expected, grids[arg.id].size) : null;
      if (!value) throw new WaitTimeout(name);
      return value;
    },
  };
  return portal;
}

test("walks every page of a case grid and reports no issue", async () => {
  const portal = fakePortal({ Grid: { size: 2, total: 5, pages: [[row("A1"), row("A2")], [row("A3"), row("A4")], [row("A5")]] } });
  const result = await new ResultCollector(portal).collect();
  assert.equal(result.issue, null);
  assert.deepEqual(result.rows.map((r) => r.case_number), ["A1", "A2", "A3", "A4", "A5"]);
  assert.equal(result.rows[0].data_url, "https://portal-nc.tylertech.cloud/Portal/Case/A1");
  assert.equal(portal.pauses, 2); // politeness delay before each page turn
});

test("a short page is never called complete: row_count_mismatch with the partial rows kept", async () => {
  const portal = fakePortal({ Grid: { size: 2, total: 4, pages: [[row("A1"), row("A2")], [row("A3")]] } });
  const result = await new ResultCollector(portal).collect();
  assert.equal(result.issue.reason, "row_count_mismatch");
  assert.equal(result.issue.diagnostics.expected, 2);
  assert.equal(result.issue.diagnostics.actual, 1);
  assert.deepEqual(result.rows.map((r) => r.case_number), ["A1", "A2", "A3"]);
});

test("a missing results grid is a missing_owner issue", async () => {
  const portal = fakePortal({}, { owner: null });
  const result = await new ResultCollector(portal).collect();
  assert.equal(result.issue.reason, "missing_owner");
  assert.deepEqual(result.rows, []);
});

test("party cards: each card's Cases grid is read and verified against its own count", async () => {
  const portal = fakePortal({
    Grid: { size: 10, total: 2, pages: [[]] },
    CaseResultsGrid_1: { size: 10, total: 2, pages: [[row("B1"), row("B2")]] },
    CaseResultsGrid_2: { size: 10, total: 1, pages: [[row("B3")]] },
  }, {
    owner: { id: "Grid", kind: "parties" },
    cards: { Grid: [
      { id: "grid_1", expected: 2, grid: "CaseResultsGrid_1" },
      { id: "grid_2", expected: 1, grid: "CaseResultsGrid_2" },
    ] },
  });
  // the outer party list counts cards, not rows
  const original = portal.call.bind(portal);
  portal.call = async (name, arg) => {
    const s = await original(name, arg);
    return name === "state" && arg.id === "Grid" ? { ...s, count: 2 } : s;
  };
  const result = await new ResultCollector(portal).collect();
  assert.equal(result.issue, null);
  assert.deepEqual(result.rows.map((r) => r.case_number).sort(), ["B1", "B2", "B3"]);
});

test("a card whose Cases count disagrees with its grid records the issue and keeps the other party", async () => {
  const portal = fakePortal({
    Grid: { size: 10, total: 2, pages: [[]] },
    CaseResultsGrid_1: { size: 10, total: 3, pages: [[row("B1"), row("B2")]] },
    CaseResultsGrid_2: { size: 10, total: 1, pages: [[row("B3")]] },
  }, {
    owner: { id: "Grid", kind: "parties" },
    cards: { Grid: [
      { id: "grid_1", expected: 3, grid: "CaseResultsGrid_1" },
      { id: "grid_2", expected: 1, grid: "CaseResultsGrid_2" },
    ] },
  });
  const original = portal.call.bind(portal);
  portal.call = async (name, arg) => {
    const s = await original(name, arg);
    return name === "state" && arg.id === "Grid" ? { ...s, count: 2 } : s;
  };
  const result = await new ResultCollector(portal).collect();
  assert.equal(result.issue.reason, "case_grid_timeout");
  assert.ok(result.rows.some((r) => r.case_number === "B3"));
});
