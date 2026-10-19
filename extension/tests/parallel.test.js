import test from "node:test";
import assert from "node:assert/strict";

import { runParallel } from "../lib/parallel.js";
import { SearchAbortedError } from "../lib/errors.js";

// A stand-in portal: spawn() makes another, connect()/close() are recorded.
function fakePortal(log, state = { opened: 0, closed: 0 }) {
  const portal = {
    id: log.workers++, stopRequested: () => false, state,
    spawn(stop) { const w = fakePortal(log, state); w.stopRequested = stop; return w; },
    async connect() { state.opened += 1; }, close() { state.closed += 1; },
    checkStop() { if (portal.stopRequested()) throw new SearchAbortedError(); },
  };
  return portal;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test("every item is handled exactly once, by up to N workers at the same time", async () => {
  const log = { workers: 0 };
  const portal = fakePortal(log);
  let live = 0, peak = 0;
  const seen = [];
  await runParallel({
    portal, items: [1, 2, 3, 4, 5, 6, 7], workers: 3, stop: () => false, stagger: 0,
    handle: async (worker, item) => { live += 1; peak = Math.max(peak, live); await sleep(15); seen.push([worker.id, item]); live -= 1; },
  });
  assert.deepEqual(seen.map((s) => s[1]).sort(), [1, 2, 3, 4, 5, 6, 7]);
  assert.equal(peak, 3);
  assert.ok(new Set(seen.map((s) => s[0])).size === 3);
  assert.deepEqual([portal.state.opened, portal.state.closed], [2, 2]); // spawned workers opened and closed; worker 0 is the caller's
});

test("never more workers than items, and one worker spawns nothing", async () => {
  const log = { workers: 0 };
  const portal = fakePortal(log);
  await runParallel({ portal, items: [1, 2], workers: 6, stop: () => false, stagger: 0, handle: async () => {} });
  assert.equal(portal.state.opened, 1);
  const solo = fakePortal({ workers: 0 });
  await runParallel({ portal: solo, items: [1, 2, 3], workers: 1, stop: () => false, stagger: 0, handle: async () => {} });
  assert.equal(solo.state.opened, 0);
});

test("the first error stops the other workers and is rethrown once all have settled", async () => {
  const portal = fakePortal({ workers: 0 });
  const handled = [];
  await assert.rejects(runParallel({
    portal, items: Array.from({ length: 12 }, (_, i) => i), workers: 3, stop: () => false, stagger: 0,
    handle: async (worker, item) => { handled.push(item); await sleep(10); if (item === 2) throw new Error("boom"); },
  }), /boom/);
  assert.ok(handled.length < 12); // the rest were not started
  assert.equal(portal.state.closed, 2); // spawned windows were still closed
});

test("the human pressing Stop ends every worker and the caller's own stop check is restored", async () => {
  const portal = fakePortal({ workers: 0 });
  const original = portal.stopRequested;
  let stopped = false;
  const handled = [];
  await runParallel({
    portal, items: Array.from({ length: 20 }, (_, i) => i), workers: 3, stop: () => stopped, stagger: 0,
    handle: async (worker, item) => { handled.push(item); await sleep(5); if (item === 4) stopped = true; },
  });
  assert.ok(handled.length < 20);
  assert.equal(portal.stopRequested, original);
});
