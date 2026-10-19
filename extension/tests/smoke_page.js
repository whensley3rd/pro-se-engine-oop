// Test hooks imported by test_extension_smoke.py into the runner page (extension pages forbid eval,
// so the test cannot ship code as a string). Each hook drives lib/portal.js with the real Chrome APIs.
import { Portal } from "../lib/portal.js";
import { downloadDocument } from "../lib/documents.js";

const make = async (events) => {
  const portal = new Portal({ delayRange: [0, 0], notify: (e) => events && events.push(e.type) });
  await portal.connect();
  return portal;
};

export async function readCase(host) {
  const portal = await make();
  await portal.goto(`${host}/Portal/case/ok`);
  await portal.handleCaptcha();
  return {
    labels: await portal.call("labelValues"), captcha: (await portal.call("captchaState")).captcha,
    events: await portal.call("eventTexts"), url: await portal.tabUrl(),
  };
}

export async function fetchDoc(host) {
  const portal = await make();
  const r = await portal.fetchIn(portal.tabId, `${host}/Portal/DocumentViewer/DisplayDoc?documentID=X`);
  return {
    status: r.status, type: r.headers["content-type"], disposition: r.headers["content-disposition"],
    length: r.data.length, head: Array.from(r.data.slice(0, 5)),
  };
}

export async function printPdf(host) {
  const portal = await make();
  await portal.goto(`${host}/Portal/case/ok`);
  const pdf = await portal.pdfOf(portal.tabId);
  return { head: Array.from(pdf.slice(0, 5)), length: pdf.length };
}

export async function popupClick(host) {
  const portal = await make();
  await portal.goto(`${host}/Portal/case/popup`);
  await chrome.scripting.executeScript({
    target: { tabId: portal.tabId }, world: "MAIN",
    func: () => document.getElementById("go").setAttribute("data-test-click", "1"),
  });
  const watch = portal.watchPopups(portal.tabId);
  await portal.clickAttr(portal.tabId, "data-test-click", "1");
  const popup = await portal.waitPopup(watch, 5000);
  watch.stop();
  const url = popup ? await portal.tabUrl(popup) : "";
  if (popup) await chrome.tabs.remove(popup);
  return { opened: popup !== null, url };
}

export function startCaptchaJob(host) {
  window.events = [];
  window.__captchaJob = (async () => {
    const portal = await make(window.events);
    await portal.goto(`${host}/Portal/case/captcha`);
    await portal.handleCaptcha();
    return "done";
  })();
}

// The click path for a document the portal opens in a popup as a bare PDF (no HTML viewer around it).
export async function clickBarePdf(host) {
  const portal = await make();
  await portal.goto(`${host}/Portal/case/bare`);
  await chrome.scripting.executeScript({
    target: { tabId: portal.tabId }, world: "MAIN",
    func: () => document.getElementById("go").setAttribute("data-prose-document-handle", "tok-1"),
  });
  const payload = await downloadDocument(portal, { token: "tok-1", filename: "x.pdf", url: "", viewer_url: "" });
  return {
    head: Array.from(payload.data.slice(0, 5)), length: payload.data.length, type: payload.contentType,
    back: await portal.tabUrl(), popups: (await chrome.tabs.query({ url: `${host}/*` })).length,
  };
}

// openCase({reuse}) keeps a settled case page that is still on screen, and reloads otherwise.
export async function reuseCase(host) {
  const portal = await make();
  portal.rows.set("C1", { case_number: "C1", data_url: `${host}/Portal/case/settled` });
  await portal.openCase("C1");
  const afterFirst = portal.pagesOpened;
  await portal.openCase("C1", { reuse: true });
  const afterReuse = portal.pagesOpened;
  await portal.goto(`${host}/Portal/case/ok`); // something else on screen: the page must be loaded again
  await portal.openCase("C1", { reuse: true });
  return { afterFirst, afterReuse, afterReload: portal.pagesOpened, url: await portal.tabUrl() };
}

// Three windows read four case pages at once through runParallel with the real Portal; the spawned windows close.
export async function parallelRead(host) {
  const { runParallel } = await import("../lib/parallel.js");
  const portal = await make();
  for (const n of ["A", "B", "C", "D"]) portal.rows.set(n, { case_number: n, data_url: `${host}/Portal/case/settled?case=${n}` });
  const before = (await chrome.windows.getAll()).length;
  const read = [];
  let peakWindows = 0;
  await runParallel({
    portal, items: ["A", "B", "C", "D"], workers: 3, stop: () => false, stagger: 200,
    handle: async (worker, number) => {
      await worker.openCase(number);
      read.push({ number, labels: await worker.call("labelValues"), tab: worker.tabId });
      peakWindows = Math.max(peakWindows, (await chrome.windows.getAll()).length);
    },
  });
  await new Promise((r) => setTimeout(r, 500));
  return { read, tabs: new Set(read.map((r) => r.tab)).size, before, peakWindows, after: (await chrome.windows.getAll()).length };
}
