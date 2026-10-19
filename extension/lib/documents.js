// Filing discovery and download, ported from src/features/_docket_documents.py
// (_DocumentBrowser). Discovery reads each section's real controls and bindings
// and never guesses an endpoint; anything it cannot verify becomes an "uncertain"
// entry that ends in IncompleteCollectionError after the documents found so far
// have been yielded.
import {
  CaptchaUnsolvedError, IncompleteCollectionError, PortalError, SearchAbortedError, WaitTimeout,
} from "./errors.js";
import { PaginationFailure, ScopedPager } from "./collector.js";
import { documentIdentity, eventTitle, viewerUrl } from "./names.js";
import { PORTAL_BASE, PORTAL_HOST } from "./parse.js";
import { sleep } from "./portal.js";

const SECTIONS = ["#case-events", "#hearings"];

function responseFilename(disposition) {
  const star = /filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/.exec(disposition || "");
  if (star) { try { return decodeURIComponent(star[1].trim()); } catch { /* fall through */ } }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(disposition || "");
  return plain ? plain[1].trim() : "";
}

function toPayload(response, filename) {
  const { status, headers, data } = response;
  // HTTP failures alone cannot establish a public-access restriction: an expired
  // signed URL or session can produce the same response. Only the portal's own
  // restriction flag counts as unavailable.
  if (status < 200 || status >= 300) throw new PortalError(`document_http_${status}`);
  if (status === 206) throw new PortalError("document_partial_response");
  const length = headers["content-length"] || "";
  const expectedSize = /^\d+$/.test(length) && !headers["content-encoding"] ? Number(length) : null;
  return {
    data, filename: responseFilename(headers["content-disposition"]) || filename,
    contentType: headers["content-type"] || "application/octet-stream", expectedSize,
  };
}

/** Portal documents found in one snapshot, plus anything that makes the snapshot uncertain. */
async function documentsOf(snapshot, section, index, uncertain, base, caseNumber) {
  const items = snapshot.documents || [];
  const advertised = snapshot.advertised || 0;
  if (advertised > items.length) {
    uncertain.push([section, index, "advertised_document_control_missing",
      { listing_kind: "document_controls", expected: advertised, actual: items.length, total: advertised, page_size: advertised, unique_cases: 1 }]);
  }
  const identities = await Promise.all(items.map((item) => documentIdentity(item)));
  const identified = identities.filter(Boolean).length;
  const out = [];
  items.forEach((item, i) => {
    const identity = identities[i];
    if (!identity) {
      const expected = Math.max(advertised, items.length);
      uncertain.push([section, index, "missing_stable_document_identity",
        { listing_kind: "document_identity", expected, actual: identified, total: expected, page_size: expected, unique_cases: 1 }]);
      return;
    }
    out.push({
      identity, filename: item.filename, token: item.token, url: item.href || "", unavailable: item.unavailable || "",
      title: eventTitle(item.event_date || "", item.event_type || "", item.event_description || ""),
      section, event_date: item.event_date || "", event_index: item.event_index || "",
      created: item.event_created || "", filed_by: item.event_filed_by || "", officer: item.event_officer || "",
      viewer_url: base ? viewerUrl(base, caseNumber, item.viewer) : "",
    });
  });
  return out;
}

function checkEventTotal(section, index, snapshot, observed, uncertain) {
  const total = snapshot.event_total;
  if (total != null && observed !== total) uncertain.push([section, index, "document_event_total_mismatch"]);
}

async function portalBase(portal) {
  try {
    const url = new URL(await portal.tabUrl());
    return /^https?:$/.test(url.protocol) ? `${url.origin}/Portal` : "";
  } catch { return PORTAL_BASE; }
}

/** Verifies the Material pager's current page, then opens the next. Returns the state to carry, or null. */
async function materialPage(portal, section, index, first, uncertain) {
  const st = await portal.call("materialState", { section });
  const size = (first || st).rows;
  let reason = "";
  if (st.navs !== 1) reason = "document_pager_ambiguous";
  else if (st.busy || st.index !== index) reason = "document_pager_page_mismatch";
  else if (st.rows < 1 || st.rows > size || (st.next && st.rows !== size) ||
    (st.data_events != null && st.data_events !== st.rows)) reason = "document_row_count_mismatch";
  else if (!st.next && index !== Math.max(0, ...st.numbers)) reason = "document_pager_end_mismatch";
  if (reason) { uncertain.push([section, index, reason]); return null; }
  if (!st.next) return null;
  const total = st.data_total;
  const expected = total != null ? Math.min(size, Math.max(0, total - index * size)) : null;
  try {
    await portal.checkpoint();
    await portal.pause();
    const arg = { section, target: index + 1, previous: st.signature, expected: expected || null, previousIds: st.event_ids || "" };
    if (!(await portal.call("materialNext", { section }))) throw new PaginationFailure(section, index + 1, "missing_next");
    try { await portal.wait("materialReady", arg, 15000, `render_wait_timeout:${section}`); } catch (error) {
      if (!(error instanceof WaitTimeout)) throw error;
      let evidence = null;
      try {
        const now = await portal.call("materialState", { section });
        evidence = { listing_kind: "events", expected: expected || 0, actual: now.rows, total: now.data_total || 0,
          page_size: 0, unique_cases: 0, widget_total: now.data_events, pager_total: now.index };
      } catch { /* evidence is optional */ }
      throw new PaginationFailure(section, index + 1, "navigation_timeout", evidence);
    }
  } catch (error) {
    if (error instanceof SearchAbortedError || error instanceof CaptchaUnsolvedError) throw error;
    const issue = error.issue;
    uncertain.push([section, index + 1, issue ? issue.reason : "document_navigation_failed", ...(issue?.diagnostics ? [issue.diagnostics] : [])]);
    return null;
  }
  return first || st;
}

/** Opens every closed expandable block of a section and returns the fresh snapshot. */
async function expandLazy(portal, section, stamp, uncertain) {
  const expanded = new Set();
  for (;;) {
    const snapshot = await portal.call("documents", { section, stamp });
    const controls = (snapshot.expansion || []).filter((c) => !expanded.has(c));
    if (!controls.length) return snapshot;
    for (const control of controls) {
      expanded.add(control);
      portal.checkStop();
      await portal.call("expandSection", { section, id: control });
      try { await portal.wait("expansionDone", { section, id: control }, 15000); } catch (error) {
        if (!(error instanceof WaitTimeout)) throw error;
        uncertain.push([section, 1, "document_expansion_timeout"]);
      }
    }
  }
}

/** Async generator of portal documents for one case; throws IncompleteCollectionError at the end if unsure. */
export async function* iterCase(portal, caseNumber) {
  portal.checkStop();
  portal.directMisses = 0; // a new case gets a fresh chance at the direct fetch
  await portal.openCase(caseNumber, { reuse: true });
  const uncertain = [];
  if (!portal.caseSettled) {
    // Still loading after the settle cap: collect what is there, but never call it complete.
    uncertain.push(["case", 1, "case_page_not_settled"]);
  }
  const base = await portalBase(portal);
  let missingSections = false;
  for (const section of SECTIONS) {
    portal.checkStop();
    const stamp = `${caseNumber}:${section}:${Math.round(performance.now())}`.replace(/[^\w:-]/g, "").slice(-20);
    let snapshot = await portal.call("documents", { section, stamp });
    if (!snapshot.exists) {
      // A case with no hearings has no Hearings section. Once the page has settled and
      // Case Events was found, that is the whole page, not a section that failed to load.
      if (section === "#hearings" && !missingSections && portal.caseSettled) continue;
      uncertain.push([section, 1, "document_section_missing"]);
      missingSections = true;
      continue;
    }
    await expandLazy(portal, section, stamp, uncertain);
    // Explicit incomplete result when a lazy section never becomes ready.
    try { await portal.wait("sectionLoaded", section, 15000); } catch (error) {
      if (!(error instanceof WaitTimeout)) throw error;
      uncertain.push([section, 1, "document_section_timeout"]);
    }
    snapshot = await portal.call("documents", { section, stamp });
    const widgets = snapshot.widgets || [];
    const owners = widgets.length ? widgets : [null];
    if (!widgets.length && !snapshot.material_pager && (snapshot.event_total || 0) > (snapshot.event_rows || 0)) {
      // The portal reports more events than are drawn and the pager is not there yet:
      // give it time to render; if it never does, the event total check reports the case.
      await portal.waitSoft("pagerRendered", section, 15000);
    }
    for (const owner of owners) {
      let index = 1;
      let material = null;
      let observed = 0;
      // With a pager, read every page before downloading anything: downloading page 1
      // takes minutes, and the case page does not reliably survive them.
      const pending = [];
      for (;;) {
        portal.checkStop();
        await portal.handleCaptcha();
        snapshot = await expandLazy(portal, section, `${stamp}-${index}`, uncertain);
        if (snapshot.unknown_pagination || snapshot.busy) uncertain.push([section, index, "unverified_document_pagination"]);
        const found = await documentsOf(snapshot, section, index, uncertain, base, caseNumber);
        if (snapshot.material_pager) pending.push(...found);
        else yield* found;
        observed += snapshot.event_rows || 0;
        if (!owner) {
          if (!snapshot.material_pager) {
            checkEventTotal(section, index, snapshot, observed, uncertain);
            break;
          }
          const before = uncertain.length;
          const outcome = await materialPage(portal, section, index, material, uncertain);
          if (!outcome) {
            if (uncertain.length === before) checkEventTotal(section, index, snapshot, observed, uncertain);
            break;
          }
          material = outcome;
          index += 1;
          continue;
        }
        const pagerOwner = { id: owner, kind: "documents" };
        const state = await portal.call("state", pagerOwner);
        const { total, size } = state;
        if (total == null || !size || state.index !== index) { uncertain.push([owner, index, "document_pager_metadata"]); break; }
        // Event grids contain no a.caseLink; use the dataSource view count as a raw event count.
        const actual = await portal.call("kendoViewCount", owner);
        const expected = Math.min(size, Math.max(0, total - (index - 1) * size));
        if (actual !== expected) {
          uncertain.push([owner, index, "document_row_count_mismatch", {
            listing_kind: "events", expected, actual: actual || 0, total, page_size: size, unique_cases: 1,
            widget_total: state.widget_total, pager_total: state.pager_total,
          }]);
          break;
        }
        if (index * size >= total) break;
        try {
          await new ScopedPager(portal, pagerOwner).advance(index + 1);
        } catch (error) {
          if (error instanceof SearchAbortedError || error instanceof CaptchaUnsolvedError) throw error;
          uncertain.push([owner, index + 1, error.issue ? error.issue.reason : "document_navigation_failed"]);
          break;
        }
        index += 1;
      }
      yield* pending;
    }
  }
  if (missingSections) {
    // Salvage identifiable controls from the page when the legacy section ids differ. Do not
    // navigate a body-wide pager or claim a complete collection without verifying those sections.
    const snapshot = await portal.call("documents", { section: "body", stamp: `fallback-${Math.round(performance.now())}` });
    yield* await documentsOf(snapshot, "body", 1, uncertain, base, caseNumber);
  }
  if (uncertain.length) {
    const [scope, index, reason, diagnostics] = uncertain[0];
    throw new IncompleteCollectionError(scope, index, reason, { diagnostics: diagnostics || null });
  }
}

// ---- download ----------------------------------------------------------------------------

async function fetchDirect(portal, url, filename) {
  const response = await portal.fetchIn(portal.tabId, url);
  if (response.status !== 200) throw new PortalError(`direct_http_${response.status}`);
  const payload = toPayload(response, filename);
  if (payload.contentType.toLowerCase().includes("html")) throw new PortalError("direct_returned_html");
  return payload;
}

async function viewerDocument(portal, tabId, url, filename, depth = 0) {
  if (!url.startsWith("blob:")) return fetchUrl(portal, url, filename, depth);
  portal.checkStop();
  const response = await portal.fetchIn(tabId, url);
  return { data: response.data, filename, contentType: response.headers["content-type"] || "application/octet-stream", expectedSize: null };
}

async function fetchUrl(portal, url, filename, depth = 0) {
  portal.checkStop();
  if (depth > 3) throw new PortalError("document_viewer_redirect_limit");
  const response = await portal.fetchIn(portal.tabId, url);
  const payload = toPayload(response, filename);
  portal.checkStop();
  if (!payload.contentType.toLowerCase().includes("html")) return payload;
  // Inspect an actual returned viewer in a job-owned tab. Never print it.
  const tab = await chrome.tabs.create({ url: "about:blank", active: false });
  try {
    await portal.gotoTab(tab.id, url);
    await portal.handleCaptchaIn(tab.id);
    const refs = await portal.callOn(tab.id, "viewerSources", null, { quick: true }).catch(() => []);
    if (!refs || !refs.length) throw new PortalError("document_html_login_or_unrecognized_viewer");
    return await viewerDocument(portal, tab.id, refs[0], filename, depth + 1);
  } finally {
    try { await chrome.tabs.remove(tab.id); } catch { /* already closed */ }
  }
}

/**
 * Bytes of one document. Order: the document's own address; the DisplayDoc address built from
 * page data (up to three tries, then the click path for the rest of the case after three
 * documents in a row missed); finally a real click on the document's control.
 * Not ported: reading the response body over CDP's Network domain and its eviction recovery.
 */
export async function downloadDocument(portal, doc) {
  portal.checkStop();
  await portal.pauseDocument();
  if (doc.url) return fetchUrl(portal, doc.url, doc.filename);
  if (doc.viewer_url && portal.directMisses < 3) {
    for (let attempt = 0; attempt < (portal.directMisses === 0 ? 3 : 1); attempt += 1) {
      try {
        const payload = await fetchDirect(portal, doc.viewer_url, doc.filename);
        portal.directMisses = 0;
        return payload;
      } catch (error) {
        if (error instanceof SearchAbortedError || error instanceof CaptchaUnsolvedError) throw error;
        // The portal's bot check answers a plain request with 202 until it clears.
        if (attempt < 2) await portal.sleepStop(Math.min(3, portal.delayRange[1]) * 1000);
      }
    }
    portal.directMisses += 1;
  }
  if (doc.viewer_url) {
    // A plain request is blocked until the browser has cleared the portal's bot check. The same
    // address in a tab clears it by itself; it needs no click handle, so it works after the pager
    // has moved on. A cleared session lets the next plain request through.
    try {
      const payload = await fetchViaTab(portal, doc.viewer_url, doc.filename);
      portal.directMisses = 0;
      return payload;
    } catch (error) {
      if (error instanceof SearchAbortedError || error instanceof CaptchaUnsolvedError) throw error;
      // the click below is the last resort
    }
  }
  return clickDocument(portal, doc);
}

const TAB_TIMEOUT_MS = 60000; // how long a viewer address may take to clear the bot check

/**
 * Loads the viewer address in a job-owned tab so the browser clears the bot check itself, then asks
 * for the bytes again with a plain request. The Python engine takes the file the tab downloads; an
 * extension cannot read a file Chrome saved to Downloads, so a download the tab starts is cancelled
 * and its file removed, and the bytes come from the same-origin fetch instead.
 */
async function fetchViaTab(portal, url, filename) {
  portal.checkStop();
  const started = [];
  const onCreated = (item) => started.push(item.id);
  chrome.downloads.onCreated.addListener(onCreated);
  const tab = await chrome.tabs.create({ url, active: false });
  try {
    // A navigation that turns into a download never completes a page load; that is expected.
    const begun = performance.now();
    while (performance.now() - begun < TAB_TIMEOUT_MS) {
      portal.checkStop();
      if (started.length) break;
      await portal.handleCaptchaIn(tab.id); // a tab that landed on the PDF viewer is a document, not a CAPTCHA
      if (await portal.waitComplete(tab.id, 500)) break;
    }
  } finally {
    chrome.downloads.onCreated.removeListener(onCreated);
    for (const id of started) {
      try { await chrome.downloads.cancel(id); } catch { /* already finished */ }
      try { await chrome.downloads.removeFile(id); } catch { /* nothing on disk */ }
      try { await chrome.downloads.erase({ id }); } catch { /* not in history */ }
    }
    try { await chrome.tabs.remove(tab.id); } catch { /* already closed */ }
  }
  return fetchDirect(portal, url, filename);
}

async function clickDocument(portal, doc) {
  const tab = portal.tabId;
  const attr = "data-prose-document-handle";
  if (!(await portal.callOn(tab, "exists", `[${attr}="${doc.token}"]`))) {
    throw new PortalError("document_handle_expired_rediscover_required");
  }
  const originalUrl = await portal.tabUrl(tab);
  const watch = portal.watchPopups(tab);
  const started = performance.now();
  const asked = new Set();
  // A popup that is the document itself (the browser's PDF viewer) cannot be scripted, so its own
  // address is requested first; only an HTML viewer page is inspected for an embedded document.
  const sources = async (id) => {
    try { return (await portal.callOn(id, "viewerSources", null, { quick: true })) || []; } catch { return []; }
  };
  const direct = async (url) => {
    if (!url.startsWith(PORTAL_HOST) || asked.has(url)) return null;
    asked.add(url);
    try {
      const payload = toPayload(await portal.fetchIn(tab, url), doc.filename);
      return payload.contentType.toLowerCase().includes("html") ? null : payload;
    } catch (error) {
      if (error instanceof SearchAbortedError || error instanceof CaptchaUnsolvedError) throw error;
      return null;
    }
  };
  try {
    await portal.clickAttr(tab, attr, doc.token);
    while (performance.now() - started < 45000) {
      portal.checkStop();
      for (const popup of watch.popups) {
        const url = await portal.tabUrl(popup);
        if (!url || url === "about:blank") continue;
        const bare = await direct(url);
        if (bare) return bare;
        await portal.handleCaptchaIn(popup);
        const refs = await sources(popup);
        if (refs.length) return await viewerDocument(portal, popup, refs[0], doc.filename);
      }
      const now = await portal.tabUrl(tab);
      if (now && now !== originalUrl) {
        const bare = await direct(now);
        if (bare) return bare;
        await portal.handleCaptchaIn(tab);
        const refs = await sources(tab);
        if (refs.length) return await viewerDocument(portal, tab, refs[0], doc.filename);
      }
      await sleep(100);
    }
    throw new PortalError("document_download_timeout");
  } finally {
    watch.stop();
    for (const id of watch.popups) { try { await chrome.tabs.remove(id); } catch { /* already closed */ } }
    if (originalUrl && (await portal.tabUrl(tab)) !== originalUrl) {
      try { await portal.gotoTab(tab, originalUrl); } catch { /* the next discovery reopens the case */ }
    }
  }
}
