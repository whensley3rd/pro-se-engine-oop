// Works through a list of cases with several portal windows at once. Worker 0 is the portal that
// ran the search; the others are spawned, each in its own window with its own tab, and closed
// afterwards. Every worker keeps its own politeness pause, so N workers make about N times the
// request rate of one: the count is the user's choice.
import { sleep } from "./portal.js";

/**
 * @param {object} o
 * @param {import("./portal.js").Portal} o.portal  the connected portal (worker 0)
 * @param {any[]} o.items
 * @param {number} o.workers
 * @param {() => boolean} o.stop  true once the human pressed Stop
 * @param {(portal, item, index) => Promise<void>} o.handle  processes one item
 * The first error stops the other workers at their next checkpoint and is rethrown once all settle.
 */
export async function runParallel({ portal, items, workers, stop, handle, stagger = 1500 }) {
  let aborting = false;
  let firstError = null;
  const combined = () => aborting || stop();
  const original = portal.stopRequested;
  portal.stopRequested = combined;
  const spawned = [];
  try {
    const count = Math.max(1, Math.min(Math.floor(workers) || 1, items.length));
    const portals = [portal];
    for (let i = 1; i < count; i += 1) {
      const worker = portal.spawn(combined);
      spawned.push(worker);
      try { await worker.connect(); } catch (error) { firstError = firstError || error; aborting = true; break; }
      portals.push(worker);
      if (stagger) await sleep(stagger); // stagger the first requests
    }
    let cursor = 0;
    await Promise.all(portals.map(async (worker) => {
      while (!combined() && cursor < items.length) {
        const index = cursor;
        cursor += 1;
        try { await handle(worker, items[index], index); } catch (error) {
          if (!firstError) firstError = error;
          aborting = true;
        }
      }
    }));
    if (firstError) throw firstError;
  } finally {
    portal.stopRequested = original;
    for (const worker of spawned) worker.close();
  }
}
