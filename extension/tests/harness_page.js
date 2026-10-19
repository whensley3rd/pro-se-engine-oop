// Loaded by test_dom_harness.py inside a page that holds the repo's synthetic portal
// markup. It runs the extension's real collector / document reader / parsers against
// that markup with an in-page portal, so the DOM readers in portal-dom.js are exercised.
import { ResultCollector } from "/lib/collector.js";
import { iterCase } from "/lib/documents.js";
import { WaitTimeout } from "/lib/errors.js";
import { parseEvents } from "/lib/parse.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const portal = {
  delayRange: [0, 0], directMisses: 0, caseSettled: true, tabId: 1, pauses: 0,
  checkStop() {}, async checkpoint() {}, async handleCaptcha() {}, async openCase() {},
  async pause() { portal.pauses += 1; }, async tabUrl() { return "https://portal-nc.tylertech.cloud/Portal/x"; },
  async sleepStop(ms) { await sleep(ms); },
  async call(name, arg = null) { return await window.__proSePortal[name](arg); },
  async wait(name, arg, timeoutMs, label = name) {
    const end = performance.now() + timeoutMs;
    for (;;) {
      const value = await portal.call(name, arg);
      if (value) return value;
      if (performance.now() > end) throw new WaitTimeout(`${label}:timeout`);
      await sleep(25);
    }
  },
  async waitSoft(name, arg, timeoutMs) {
    try { return await portal.wait(name, arg, timeoutMs); } catch (e) { if (e instanceof WaitTimeout) return false; throw e; }
  },
};

window.harness = {
  async collect(timeoutMs = 350) {
    const result = await new ResultCollector(portal, { timeoutMs }).collect();
    return { numbers: result.rows.map((r) => r.case_number), urls: result.rows.map((r) => r.data_url), issue: result.issue };
  },
  async docs() {
    const docs = [];
    let error = null;
    try { for await (const d of iterCase(portal, "C1")) docs.push(d); } catch (e) { error = { name: e.name, reason: e.reason, scope: e.scope }; }
    return { docs, error };
  },
  async events() { return parseEvents(await portal.call("eventTexts")); },
  snapshot(section) { return window.__proSePortal.documents({ section, stamp: "t" }); },
  trace: () => window.trace,
};
window.harnessReady = true;
