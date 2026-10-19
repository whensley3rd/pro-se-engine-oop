// Drives one portal tab. This is the extension's counterpart of
// docket._PlaywrightPortal: navigation, waiting, CAPTCHA gating, the Smart Search
// form, case pages and docket printing. Page-side reads live in portal-dom.js and
// run in the page's MAIN world; this file only orchestrates them.
import {
  BrowserUnavailableError, CaptchaUnsolvedError, PortalError, SearchAbortedError, WaitTimeout,
} from "./errors.js";
import {
  PORTAL_HOST, SEARCH_BY, SEARCH_URL, caseDetailFrom, parseEvents, parseJudge, resolveStatus,
} from "./parse.js";

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const MANAGED_TEXT_IDS = [
  "caseCriteria_SearchCriteria", "caseCriteria_NameLast", "caseCriteria_NameFirst", "caseCriteria_NameMiddle",
  "caseCriteria.FileDateStart", "caseCriteria.FileDateEnd", "caseCriteria.DOBFrom", "caseCriteria.DOBTo",
];
const MANAGED_COMBO_IDS = ["caseCriteria_CaseType", "caseCriteria_CaseStatus"];
const TRANSIENT = /Frame with ID|frame was removed|Cannot access contents|Cannot access a chrome|context was destroyed|No frame|navigated|Receiving end does not exist|Could not establish connection|The tab was closed before|Extension context/i;
const TAB_GONE = /No tab with id|tab was closed|Invalid tab ID/i;

const nowMs = () => performance.now();

export class Portal {
  /**
   * @param {object} o
   * @param {[number, number]} o.delayRange  politeness delay between page navigations, seconds
   * @param {() => boolean} o.stop           true once the human pressed Stop
   * @param {(event: object) => void} o.notify  status events for the UI ({type:"captcha"|"captcha-cleared"})
   */
  constructor({ delayRange = [5, 10], stop = () => false, notify = () => {}, own = false } = {}) {
    this.own = own; // a spawned worker owns its window and closes it
    this.delayRange = delayRange;
    this.stopRequested = stop;
    this.notify = notify;
    this.tabId = null;
    this.windowId = null;
    this.rows = new Map();
    this.pagesOpened = 0;
    this.caseSettled = true;
    this.openedCase = null; // the case whose settled page is on screen
    this.directMisses = 0;
    this.closed = false;
    this.captchaMs = 0; // human time, excluded from every wait budget
    this.onRemoved = (id) => { if (id === this.tabId) this.closed = true; };
  }

  // ---- connection -----------------------------------------------------------

  async connect() {
    if (typeof chrome === "undefined" || !chrome.tabs || !chrome.scripting) {
      throw new BrowserUnavailableError("not running as an extension");
    }
    try {
      let tab;
      if (this.own) {
        // Its own window: a background tab in a shared window is throttled by Chrome.
        const win = await chrome.windows.create({ url: "about:blank", focused: false, state: "normal", width: 1000, height: 760 });
        this.windowId = win.id;
        tab = win.tabs[0];
      } else {
        const existing = await chrome.tabs.query({ url: `${PORTAL_HOST}/*` });
        tab = existing[0] || await chrome.tabs.create({ url: SEARCH_URL, active: true });
      }
      this.tabId = tab.id;
      chrome.tabs.onRemoved.addListener(this.onRemoved);
    } catch (error) {
      throw new BrowserUnavailableError(String(error?.message || error));
    }
  }

  close() {
    try { chrome.tabs.onRemoved.removeListener(this.onRemoved); } catch { /* already detached */ }
    if (this.own && this.windowId != null) {
      const id = this.windowId;
      this.windowId = null;
      chrome.windows.remove(id).catch(() => {}); // already closed
    }
  }

  /** Another portal for the same session in its own window; shares this one's result rows. */
  spawn(stop) {
    const worker = new Portal({ delayRange: this.delayRange, stop, notify: this.notify, own: true });
    worker.rows = this.rows;
    return worker;
  }

  checkStop() {
    if (this.stopRequested()) throw new SearchAbortedError();
  }

  async sleepStop(ms) {
    const end = nowMs() + ms;
    while (nowMs() < end) {
      this.checkStop();
      await sleep(Math.min(100, Math.max(0, end - nowMs())));
    }
  }

  // ---- running page code ------------------------------------------------------

  /** One call into window.__proSePortal of `tabId`, injecting it on a fresh page load. */
  async callOn(tabId, name, arg = null, { quick = false } = {}) {
    for (let attempt = 0; ; attempt += 1) {
      try {
        const run = () => chrome.scripting.executeScript({
          target: { tabId }, world: "MAIN",
          func: (n, a) => (window.__proSePortal ? window.__proSePortal[n](a) : { __missing: true }),
          args: [name, arg],
        });
        let [result] = await run();
        if (result?.result?.__missing) {
          await chrome.scripting.executeScript({ target: { tabId }, world: "MAIN", files: ["portal-dom.js"] });
          [result] = await run();
        }
        return result?.result;
      } catch (error) {
        const message = String(error?.message || error);
        if (TAB_GONE.test(message)) { this.closed = true; throw new BrowserUnavailableError(message); }
        if (quick || attempt >= 3 || !TRANSIENT.test(message)) throw new PortalError(`${name}: ${message}`);
        await this.waitReady(tabId, 15000); // a navigation destroyed the context: let the new page load
      }
    }
  }

  call(name, arg = null) { return this.callOn(this.tabId, name, arg); }

  /**
   * CAPTCHA gate for a job-owned tab (a viewer popup). The browser's own PDF viewer cannot be
   * scripted; such a page is a document, not a CAPTCHA, so a failed injection answers "no" at once.
   */
  async handleCaptchaIn(tabId) {
    let present = false;
    try { present = (await this.callOn(tabId, "captchaState", null, { quick: true })).captcha; } catch (error) {
      if (error instanceof BrowserUnavailableError) throw error;
    }
    if (!present) return;
    const original = this.tabId;
    this.tabId = tabId;
    try { await this.handleCaptcha(); } finally { this.tabId = original; }
  }

  /** document.readyState of `tabId` reaches interactive; never throws on timeout. */
  async waitReady(tabId, timeoutMs) {
    const end = nowMs() + timeoutMs;
    while (nowMs() < end) {
      this.checkStop();
      try {
        const [r] = await chrome.scripting.executeScript({ target: { tabId }, func: () => document.readyState });
        if (r?.result === "interactive" || r?.result === "complete") return true;
      } catch { /* mid-navigation */ }
      await sleep(150);
    }
    return false;
  }

  async tabUrl(tabId = this.tabId) {
    try { return (await chrome.tabs.get(tabId)).url || ""; } catch { return ""; }
  }

  /** chrome.tabs.update + wait for the new document (Playwright's goto, domcontentloaded). */
  async gotoTab(tabId, url, timeoutMs = 30000) {
    const loaded = new Promise((resolve, reject) => {
      const done = (fn, value) => {
        clearTimeout(timer);
        chrome.webNavigation.onDOMContentLoaded.removeListener(onLoaded);
        chrome.webNavigation.onErrorOccurred.removeListener(onError);
        fn(value);
      };
      const onLoaded = (d) => { if (d.tabId === tabId && d.frameId === 0) done(resolve); };
      const onError = (d) => { if (d.tabId === tabId && d.frameId === 0) done(reject, new Error(`navigation_interrupted:${d.error}`)); };
      const timer = setTimeout(() => done(reject, new WaitTimeout(`goto_timeout:${url}`)), timeoutMs);
      chrome.webNavigation.onDOMContentLoaded.addListener(onLoaded);
      chrome.webNavigation.onErrorOccurred.addListener(onError);
    });
    loaded.catch(() => {}); // surfaced by the await below
    await chrome.tabs.update(tabId, { url });
    await loaded;
  }

  async goto(url) {
    this.checkStop();
    try {
      await this.gotoTab(this.tabId, url);
    } catch (error) {
      if (error instanceof WaitTimeout) throw new PortalError(error.message);
      if (this.closed) throw new BrowserUnavailableError(String(error.message));
      // A portal/WAF redirect can interrupt a navigation. Retry the same address once;
      // an unrelated page is never accepted as this one.
      await this.waitReady(this.tabId, 15000);
      await this.handleCaptcha();
      await this.pause();
      try { await this.gotoTab(this.tabId, url); } catch (retry) { throw new PortalError(String(retry.message)); }
    }
  }

  // ---- waiting ------------------------------------------------------------------

  /** Stop check, then CAPTCHA/WAF gate, then stop check (the collector's checkpoint). */
  async checkpoint() {
    this.checkStop();
    await this.handleCaptcha();
    this.checkStop();
  }

  /** Poll window.__proSePortal[name](arg) until truthy. CAPTCHA time does not spend the budget. */
  async wait(name, arg, timeoutMs, label = name) {
    let deadline = nowMs() + timeoutMs;
    for (;;) {
      const started = nowMs();
      await this.checkpoint();
      deadline += nowMs() - started;
      const remaining = deadline - nowMs();
      if (remaining <= 0) throw new WaitTimeout(`${label}:timeout`);
      let value = false;
      try { value = await this.call(name, arg); } catch (error) {
        if (error instanceof BrowserUnavailableError || error instanceof SearchAbortedError) throw error;
      }
      if (value) { await this.checkpoint(); return value; }
      await this.sleepStop(Math.min(250, remaining));
    }
  }

  /** Like wait(), but a timeout is not an error (`best-effort` waits in the Python code). */
  async waitSoft(name, arg, timeoutMs) {
    try { return await this.wait(name, arg, timeoutMs); } catch (error) {
      if (error instanceof WaitTimeout) return false;
      throw error;
    }
  }

  async pause() {
    if (this.pagesOpened && this.delayRange[1] > 0) {
      const [lo, hi] = this.delayRange;
      await this.sleepStop((lo + Math.random() * (hi - lo)) * 1000);
    }
    this.pagesOpened += 1;
  }

  /** Short delay between documents on an already-loaded page (a click is not a navigation). */
  async pauseDocument() {
    const lo = Math.min(this.delayRange[0], 1), hi = Math.min(this.delayRange[1], 2);
    if (hi > 0) await this.sleepStop((lo + Math.random() * (hi - lo)) * 1000);
  }

  // ---- WAF / CAPTCHA --------------------------------------------------------------

  async captchaState() {
    for (let attempt = 0; ; attempt += 1) {
      try { return await this.call("captchaState"); } catch (error) {
        if (attempt >= 2 || error instanceof BrowserUnavailableError) throw error;
        await this.waitReady(this.tabId, 15000);
      }
    }
  }

  async waitOutSilentChallenge(waitMs = 20000) {
    const end = nowMs() + waitMs;
    while (nowMs() < end) {
      let state = null;
      try { state = await this.call("captchaState"); } catch (error) {
        if (error instanceof BrowserUnavailableError) throw error; // the challenge page reloads itself mid-query
      }
      if (state && !state.silent) return;
      await this.sleepStop(500);
    }
    throw new PortalError("WAF challenge did not clear");
  }

  /** Block while the page is a CAPTCHA. The human solves it in the tab; it is never automated. */
  async handleCaptcha() {
    await this.waitOutSilentChallenge();
    if (!(await this.captchaState()).captcha) return;
    const started = nowMs();
    this.notify({ type: "captcha" });
    try {
      const tab = await chrome.tabs.update(this.tabId, { active: true });
      if (tab && tab.windowId != null) await chrome.windows.update(tab.windowId, { focused: true, drawAttention: true });
    } catch { /* tab gone: surfaced by the next call */ }
    try {
      for (;;) {
        this.checkStop();
        await sleep(1000);
        let state = null;
        try { state = await this.call("captchaState"); } catch (error) {
          if (error instanceof BrowserUnavailableError) throw error;
        }
        if (state && !state.captcha) break;
      }
      await this.waitReady(this.tabId, 15000);
      await this.waitOutSilentChallenge();
      if ((await this.captchaState()).captcha) throw new CaptchaUnsolvedError();
    } finally {
      this.captchaMs += nowMs() - started;
      this.notify({ type: "captcha-cleared" });
    }
  }

  // ---- Smart Search ---------------------------------------------------------------

  async fillField(id, value) {
    const r = await this.call("fill", { id, value });
    if (r !== "ok") throw new PortalError(`field ${id} not found`);
  }

  async setCombo(selector, value) {
    const r = await this.call("setCombo", { selector, value });
    if (r !== "set" && r !== "already") throw new PortalError(`${selector}: ${r}`);
  }

  async waitEnabled(selector, timeoutMs) {
    try { await this.wait("enabledVisible", selector, timeoutMs); } catch (error) {
      if (error instanceof WaitTimeout) throw new PortalError(`${selector} did not become available`);
      throw error;
    }
  }

  async openAdvanced() {
    if (await this.call("isVisible", "[id='caseCriteria.FileDateStart']")) return;
    if (!(await this.call("isVisible", "#AdvOptions"))) throw new PortalError("#AdvOptions link not found");
    await this.call("clickSelector", "#AdvOptions");
    try { await this.wait("isVisible", "[id='caseCriteria.FileDateStart']", 5000); } catch (error) {
      if (error instanceof WaitTimeout) throw new PortalError("advanced panel did not expand");
      throw error;
    }
  }

  /** Fills and submits the Smart Search form and returns the collector's input (the results page is open). */
  async submitSearch(params) {
    const mode = params.mode;
    if ((params.dob_from || params.dob_to) && !["party", "case_number"].includes(mode)) {
      throw new PortalError("dob_mode");
    }
    if (mode === "party" && !(params.first_name || "").trim()) throw new PortalError("party name search needs a first name");
    this.rows = new Map();
    this.openedCase = null;
    await this.goto(SEARCH_URL);
    await this.handleCaptcha();
    try {
      await this.wait("formReady", null, 15000, "search_form");
    } catch (error) {
      if (error instanceof WaitTimeout) throw new PortalError("search form did not load");
      throw error;
    }
    await this.call("clearFields", { textIds: MANAGED_TEXT_IDS, comboIds: MANAGED_COMBO_IDS });
    await this.openAdvanced();
    await this.setCombo("[name='caseCriteria.SearchBy']", SEARCH_BY[mode]);

    if (mode === "party") {
      await this.waitEnabled("#caseCriteria_NameLast", 8000);
      await this.fillField("caseCriteria_NameLast", params.last_name.trim());
      await this.fillField("caseCriteria_NameFirst", params.first_name.trim());
    } else if (mode === "attorney") {
      await this.waitEnabled("#caseCriteria_SearchCriteria", 15000);
      await this.fillField("caseCriteria_SearchCriteria", params.bar_number.trim());
    } else if (mode === "case_number") {
      await this.waitEnabled("#caseCriteria_SearchCriteria", 15000);
      await this.fillField("caseCriteria_SearchCriteria", params.case_number.trim());
    }
    const us = (iso) => `${iso.slice(5, 7)}/${iso.slice(8, 10)}/${iso.slice(0, 4)}`;
    if (params.start_date) await this.fillField("caseCriteria.FileDateStart", us(params.start_date));
    if (params.end_date) await this.fillField("caseCriteria.FileDateEnd", us(params.end_date));
    if (params.dob_from) await this.fillField("caseCriteria.DOBFrom", us(params.dob_from));
    if (params.dob_to) await this.fillField("caseCriteria.DOBTo", us(params.dob_to));
    const status = resolveStatus(params.status || "");
    if (status === null) throw new PortalError(`unknown case status ${JSON.stringify(params.status)}`);
    if (status) await this.setCombo("#caseCriteria_CaseStatus", status);

    if (!(await this.call("isVisible", "#btnSSSubmit"))) throw new PortalError("submit button not visible");
    await this.call("clickSelector", "#btnSSSubmit");

    // The portal navigates to WorkspaceMode and loads results by AJAX behind a .loading spinner.
    await this.waitUrl(/\/WorkspaceMode/, 20000);
    await this.waitSoft("loadingPresent", null, 10000);
    await this.waitGone("loadingPresent", 60000);
    await this.handleCaptcha();
    if (!(await this.waitSoft("resultsPresent", null, 15000))) {
      const messages = (await this.call("validationMessages")) || [];
      if (messages.length) throw new PortalError("portal rejected the search: " + messages.join(" | "));
      if (await this.call("noResults")) return { empty: true };
      throw new PortalError("search_results_timeout");
    }
    return { empty: false };
  }

  async waitUrl(pattern, timeoutMs) {
    const end = nowMs() + timeoutMs;
    while (nowMs() < end) {
      this.checkStop();
      if (pattern.test(await this.tabUrl())) return true;
      await sleep(250);
    }
    return false; // already there / not needed: results readiness is checked afterwards
  }

  async waitGone(name, timeoutMs) {
    const end = nowMs() + timeoutMs;
    while (nowMs() < end) {
      await this.checkpoint();
      let present = false;
      try { present = await this.call(name); } catch (error) {
        if (error instanceof BrowserUnavailableError) throw error;
      }
      if (!present) return true;
      await this.sleepStop(250);
    }
    return false;
  }

  // ---- case page --------------------------------------------------------------------

  /**
   * Opens the case page and waits for it to settle. With `reuse`, a case page that this portal
   * opened and settled a moment ago (the docket was just printed from it) and that is still on
   * screen is kept instead of loaded again, which saves the pause, the load and the settle wait.
   */
  async openCase(caseNumber, { reuse = false } = {}) {
    const row = this.rows.get(caseNumber);
    if (!row || !row.data_url) throw new PortalError(`${caseNumber} is not in the last result list`);
    if (reuse && this.openedCase === caseNumber && this.caseSettled && sameAddress(await this.tabUrl(), row.data_url)) {
      await this.handleCaptcha();
      return row;
    }
    this.openedCase = null;
    await this.pause();
    await this.goto(row.data_url);
    await this.handleCaptcha();
    // Sections load independently by AJAX; an empty section never shows these nodes, so each wait is best-effort.
    await this.waitSoft("labelReady", null, 15000);
    for (const sec of ["#case-events", "#hearings"]) await this.waitSoft("sectionReady", sec, 8000);
    this.caseSettled = await this.waitForCasePage();
    this.openedCase = caseNumber;
    return row;
  }

  /**
   * Waits for the "Financial Information" heading (the last section), then 3 s more. A case
   * without that section is settled once its section cards are present, nothing is loading and
   * the page has been unchanged for 5 s. False if neither happens within 45 s (human time excluded).
   */
  async waitForCasePage() {
    const EXTRA = 3000, QUIET = 5000, MAX = 45000;
    let deadline = nowMs() + MAX;
    let last = null, quietSince = null;
    for (;;) {
      const started = nowMs();
      await this.handleCaptcha();
      deadline += nowMs() - started;
      if (await this.call("casePageEnd")) { await this.sleepStop(EXTRA); break; }
      const state = (await this.call("casePageSignature")) || {};
      const now = nowMs();
      if (!state.sections || state.busy || state.signature !== last) { last = state.signature; quietSince = now; }
      else if (now - quietSince >= QUIET) break;
      if (now >= deadline) return false;
      await this.sleepStop(250);
    }
    await this.handleCaptcha();
    return true;
  }

  async fetchCase(caseNumber) {
    const row = await this.openCase(caseNumber);
    const lv = (await this.call("labelValues")) || {};
    const judge = parseJudge(await this.call("hearingsText"));
    const events = parseEvents(await this.call("eventTexts"));
    return caseDetailFrom(row, lv, judge, events);
  }

  // ---- trusted input and PDF printing (chrome.debugger) -------------------------------

  async withDebugger(tabId, fn) {
    const target = { tabId };
    try { await chrome.debugger.attach(target, "1.3"); } catch (error) {
      throw new PortalError(`debugger_unavailable: ${String(error?.message || error)}`);
    }
    try {
      return await fn((method, params) => chrome.debugger.sendCommand(target, method, params));
    } finally {
      try { await chrome.debugger.detach(target); } catch { /* tab closed */ }
    }
  }

  /** A real mouse click on the element with `attr="value"` — it carries user activation, so popups open. */
  async clickAttr(tabId, attr, value) {
    const rect = await this.callOn(tabId, "rectOf", { attr, value });
    if (!rect) throw new PortalError("click_target_not_visible");
    await this.withDebugger(tabId, async (send) => {
      const base = { x: rect.x, y: rect.y, button: "left", clickCount: 1 };
      await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: rect.x, y: rect.y });
      await send("Input.dispatchMouseEvent", { ...base, type: "mousePressed", buttons: 1 });
      await send("Input.dispatchMouseEvent", { ...base, type: "mouseReleased", buttons: 0 });
    });
  }

  async pdfOf(tabId) {
    const result = await this.withDebugger(tabId, (send) => send("Page.printToPDF", {
      printBackground: true, preferCSSPageSize: true, paperWidth: 8.5, paperHeight: 11,
      marginTop: 0.4, marginBottom: 0.4, marginLeft: 0.4, marginRight: 0.4,
    }));
    if (!result?.data) throw new PortalError("Page.printToPDF returned no data");
    return base64ToBytes(result.data);
  }

  /** Tabs opened by `tabId` (or by tabs it opened) while this watcher is live. */
  watchPopups(tabId) {
    const tracked = new Set([tabId]);
    const popups = [];
    const listener = (tab) => {
      if (tab.openerTabId != null && tracked.has(tab.openerTabId)) { tracked.add(tab.id); popups.push(tab.id); }
    };
    chrome.tabs.onCreated.addListener(listener);
    return { popups, stop: () => chrome.tabs.onCreated.removeListener(listener) };
  }

  async waitPopup(watch, timeoutMs) {
    const end = nowMs() + timeoutMs;
    while (nowMs() < end && !watch.popups.length) { this.checkStop(); await sleep(100); }
    return watch.popups[0] ?? null;
  }

  async printDocket(caseNumber) {
    await this.openCase(caseNumber);
    // A half-loaded docket would be kept forever (dockets are not re-printed).
    if (!this.caseSettled) throw new PortalError("case_page_not_settled");
    const tab = this.tabId;
    await this.call("neuterPrint"); // no native print dialog can hang the browser; the debugger prints
    const controls = (await this.call("printControls")) || [];
    const control = controls.find((c) => c.label.includes("all")) || controls[0];
    if (!control) return this.pdfOf(tab);
    const watch = this.watchPopups(tab);
    let popup = null;
    try {
      await this.clickAttr(tab, "data-prose-print", String(control.n));
      popup = await this.waitPopup(watch, 8000);
      if (popup == null) return this.pdfOf(tab); // the control navigated in place or was inert
      await this.waitComplete(popup, 10000);
      await sleep(1500);
      await this.callOn(popup, "neuterPrint");
      return await this.pdfOf(popup);
    } finally {
      watch.stop();
      for (const id of watch.popups) { try { await chrome.tabs.remove(id); } catch { /* already closed */ } }
    }
  }

  async waitComplete(tabId, timeoutMs) {
    const end = nowMs() + timeoutMs;
    while (nowMs() < end) {
      this.checkStop();
      try { if ((await chrome.tabs.get(tabId)).status === "complete") return true; } catch { return false; }
      await sleep(150);
    }
    return false;
  }

  // ---- bytes ---------------------------------------------------------------------------

  /** Authenticated GET inside `tabId` (same origin, browser session). Returns {status, headers, data, url}. */
  async fetchIn(tabId, url, timeoutMs = 45000) {
    let r;
    try { r = await this.callOn(tabId, "fetchBytes", { url, timeoutMs }); } catch (error) {
      throw new PortalError(`fetch_failed: ${error.message}`);
    }
    if (!r || typeof r.status !== "number") throw new PortalError("fetch_failed");
    return { status: r.status, url: r.url, headers: r.headers, data: base64ToBytes(r.b64) };
  }
}

function sameAddress(a, b) {
  try {
    const x = new URL(a), y = new URL(b);
    return x.origin === y.origin && x.pathname === y.pathname && x.search === y.search;
  } catch { return false; }
}

export function base64ToBytes(b64) {
  const binary = atob(b64);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}
