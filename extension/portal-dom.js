// Runs in the page's MAIN world (injected by lib/portal.js), because the Tyler
// portal's state lives in window.jQuery / Kendo widgets / AngularJS scopes that
// an isolated content script cannot see. Every function is a port of a snippet
// from src/features/docket.py, _docket_pagination.py or _docket_documents.py
// and returns plain JSON. Nothing here clicks a link that leaves the page or
// changes portal data; the document handlers only read bindings, never call them.
(() => {
  if (window.__proSePortal) return;

  const visible = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";

  // ---- results ownership / pagination (_docket_pagination._DOM) -------------

  function dom(arg) {
    const root = document.getElementById(arg.id);
    const inner = 'div[id^="CaseResultsGrid_"]';
    const jq = window.jQuery;
    const widgets = root && jq ? jq(root).data() : {};
    const widget = widgets.kendoGrid || widgets.kendoListView;
    const ds = widget && widget.dataSource;
    const owned = (el) => root && root.contains(el) &&
      (arg.kind === "parties" ? !el.closest(inner) && !el.closest(".party-card")
        : (!el.closest(inner) || el.closest(inner) === root));
    let pager = widget && widget.pager && widget.pager.element && widget.pager.element[0];
    if (!pager && ds && jq) {
      const matches = Array.from(document.querySelectorAll(".k-pager-wrap")).filter((el) => {
        const p = jq(el).data("kendoPager");
        return p && p.dataSource === ds;
      });
      if (matches.length === 1) pager = matches[0];
    }
    if (!pager && root) {
      const matches = Array.from(root.querySelectorAll(".k-pager-wrap")).filter(owned);
      if (matches.length === 1) pager = matches[0];
    }
    const cards = root ? Array.from(root.querySelectorAll(".party-card")) : [];
    const links = root ? Array.from(root.querySelectorAll("a.caseLink")).filter(owned) : [];
    const rows = links.map((a) => {
      const row = a.closest("tr");
      const cell = (cls) => { const c = row && row.querySelector("td." + cls); return c ? c.innerText.trim() : ""; };
      const style = row && row.querySelector(".big-search-type");
      return {
        case_number: a.textContent.trim(), data_url: a.getAttribute("data-url") || "",
        style: style ? (style.getAttribute("title") || style.innerText.trim()) : "",
        filed_date: cell("party-case-filedate"), case_type: cell("party-case-type"),
        status: cell("party-case-status"), location: cell("party-case-location"),
      };
    });
    const info = pager && pager.querySelector(".k-pager-info");
    const range = info && info.textContent.replace(/,/g, "").match(/(\d+)\s*[-–]\s*(\d+)\s+of\s+(\d+)/i);
    const selected = pager && pager.querySelector(
      '.k-pager-numbers .k-state-selected, .k-pager-numbers .k-selected, [aria-current="page"]');
    const sizeInput = pager && pager.querySelector(".k-pager-sizes select");
    const next = pager && pager.querySelector('[title="Go to the next page"], [aria-label="Go to the next page"]');
    const enabled = !!next && !next.matches('.k-state-disabled, .k-disabled, [aria-disabled="true"], [disabled]');
    const count = arg.kind === "parties" ? cards.length
      : (arg.kind === "documents" && ds ? ds.view().length : rows.length);
    const selectedIndex = selected ? Number(selected.getAttribute("data-page") || selected.textContent.trim()) : null;
    const rangeSize = range ? (selectedIndex > 1 ? (Number(range[1]) - 1) / (selectedIndex - 1)
      : Number(range[2]) - Number(range[1]) + 1) : null;
    // The portal's party list widget can answer pageSize() with nothing (NaN).
    const dsSize = ds ? Number(ds.pageSize()) : NaN;
    const size = Number.isFinite(dsSize) && dsSize >= 1 ? dsSize : (sizeInput ? Number(sizeInput.value) : rangeSize);
    const index = selectedIndex || (ds ? Number(ds.page() || 1)
      : (range && size ? Math.floor((Number(range[1]) - 1) / size) + 1 : null));
    // dataSource.total() can be 1 despite a correct rendered pager: read this
    // owner's pager and keep both numbers for mismatch diagnostics.
    const widgetTotal = ds ? Number(ds.total()) : null;
    const pagerTotal = range ? Number(range[3]) : null;
    const total = pagerTotal !== null ? pagerTotal : widgetTotal;
    const busy = !!(ds && (ds._requestInProgress || ds._pending)) ||
      !!(root && root.getAttribute("aria-busy") === "true") ||
      !!(root && Array.from(root.querySelectorAll(".k-loading-mask")).some((el) => owned(el) && el.getClientRects().length));
    const finite = (n) => (Number.isFinite(n) ? n : null);
    const state = {
      exists: !!root, index: finite(index) || (!pager ? 1 : null), size: finite(size), total: finite(total),
      widget_total: finite(widgetTotal), pager_total: finite(pagerTotal), count, next: enabled, pager: !!pager, busy, rows,
      cards: cards.map((c) => {
        const label = c.querySelector('.party-card-row[data-ctype="case"]');
        const gid = c.id.replace(/^grid_/, "CaseResultsGrid_");
        const grid = c.querySelector(inner) || document.getElementById(gid);
        return {
          id: c.id, expected: label ? Number(label.getAttribute("data-count")) : null,
          grid: grid && root.contains(grid) ? grid.id : null,
        };
      }),
    };
    return { root, widget, owned, next, enabled, state };
  }

  const state = (arg) => dom(arg).state;

  const settled = (arg) => {
    const s = dom(arg).state;
    if (s.busy) return false;
    if (s.total === null || !s.size) return true;
    return s.count === Math.min(s.size, s.total);
  };

  const discover = () => {
    let root = document.getElementById("Grid");
    if (!root) {
      const candidates = Array.from(document.querySelectorAll(".k-grid, .k-listview"))
        .filter((g) => !g.closest(".party-card") && !g.id.startsWith("CaseResultsGrid_") &&
          g.querySelector("a.caseLink, .party-card"));
      if (candidates.length === 1 && candidates[0].id) root = candidates[0];
    }
    if (!root) return null;
    const data = window.jQuery ? window.jQuery(root).data() : {};
    return { id: root.id, kind: root.querySelector(".party-card") || data.kendoListView ? "parties" : "cases" };
  };

  const expand = (id) => {
    const card = document.getElementById(id);
    const label = card && card.querySelector('.party-card-row[data-ctype="case"]');
    if (label) { label.click(); return true; }
    return false;
  };

  const nav = (arg) => {
    const { root, widget, owned, next, enabled } = dom(arg);
    if (!root || !enabled) return false;
    const watches = (window.__proSePagerWatches = window.__proSePagerWatches || {});
    const watch = { fresh: false };
    // An active-page label change alone is insufficient. Observe only result
    // content; identical data on successive pages is valid after a fresh render.
    const relevant = (node) => {
      const el = node.nodeType === 1 ? node : node.parentElement;
      if (!el || el.closest(".k-pager-wrap")) return false;
      if (el.id === arg.id) return true;
      if (arg.kind === "parties") {
        return root.contains(el) && (el.matches(".party-card") || !!el.querySelector(".party-card"));
      }
      if (arg.kind === "documents") return root.contains(el);
      return owned(el) && (el.matches("tr, a.caseLink, tbody") || !!el.closest("tr") || !!el.querySelector("a.caseLink"));
    };
    const observer = new MutationObserver((records) => {
      if (records.some((r) => (relevant(r.target) && r.type === "characterData") ||
        Array.from(r.addedNodes).some(relevant) || Array.from(r.removedNodes).some(relevant))) watch.fresh = true;
    });
    observer.observe(root.parentElement || root, { subtree: true, childList: true, characterData: true });
    const bound = () => { watch.fresh = true; };
    if (widget && widget.bind) widget.bind("dataBound", bound);
    watch.cleanup = () => { observer.disconnect(); if (widget && widget.unbind) widget.unbind("dataBound", bound); };
    watches[arg.token] = watch;
    next.click();
    return true;
  };

  const ready = (arg) => {
    const s = dom(arg).state;
    const watch = (window.__proSePagerWatches || {})[arg.token];
    const expected = s.size && s.total !== null
      ? Math.min(s.size, Math.max(0, s.total - (arg.target - 1) * s.size)) : null;
    return !!watch && watch.fresh && !s.busy && s.index === arg.target &&
      (expected === null ? s.count > 0 : s.count === expected);
  };

  const clean = (token) => {
    const watches = window.__proSePagerWatches || {};
    if (watches[token]) { watches[token].cleanup(); delete watches[token]; }
  };

  // The card's Cases grid has appeared (returns its id), and has loaded.
  const cardGrid = (arg) => {
    const card = dom(arg).state.cards.find((c) => c.id === arg.card);
    return card && card.grid;
  };
  const casesReady = (arg) => {
    const s = dom(arg).state;
    return !s.busy && s.total === arg.expected && s.count === Math.min(s.size || arg.expected, arg.expected);
  };

  // ---- Smart Search form -----------------------------------------------------

  const formReady = () => !!document.querySelector("#caseCriteria_SearchBy") &&
    !!(window.jQuery && window.jQuery("#caseCriteria_SearchBy").data("kendoComboBox"));

  const clearFields = ({ textIds, comboIds }) => {
    let cleared = 0;
    for (const id of textIds) {
      const el = document.getElementById(id);
      if (el && el.value) {
        el.value = "";
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
        cleared += 1;
      }
    }
    if (window.jQuery) {
      for (const id of comboIds) {
        const w = window.jQuery("#" + id).data("kendoComboBox");
        if (w && w.value()) { w.value(""); w.trigger("change"); cleared += 1; }
      }
    }
    return cleared;
  };

  const setCombo = ({ selector, value }) => {
    const input = document.querySelector(selector);
    if (!input || !window.jQuery) return "no-jquery-or-input";
    const widget = window.jQuery(input).data("kendoComboBox");
    if (!widget) return "no-widget";
    if (widget.value() === value) return "already";
    widget.value(value);
    widget.trigger("change");
    return "set";
  };

  const fill = ({ id, value }) => {
    const el = document.getElementById(id) || document.querySelector(`[id='${id}']`);
    if (!el) return "missing";
    el.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.blur();
    return "ok";
  };

  const enabledVisible = (selector) => {
    const el = document.querySelector(selector);
    return !!el && !el.disabled && visible(el);
  };
  const isVisible = (selector) => visible(document.querySelector(selector));
  const exists = (selector) => !!document.querySelector(selector);
  const clickSelector = (selector) => {
    const el = document.querySelector(selector);
    if (!el) return false;
    el.click();
    return true;
  };
  const loadingPresent = () => !!document.querySelector(".loading");
  const resultsPresent = () => !!document.querySelector("#Grid, a.caseLink, .party-card");
  const validationMessages = () => Array.from(document.querySelectorAll('[data-valmsg-summary="true"] li'))
    .map((li) => li.textContent.trim()).filter((t) => t);
  const noResults = () => Array.from(document.querySelectorAll(".k-nodata, .k-no-data, #Grid .k-pager-info"))
    .some((el) => /no (records|results|items)|0\s*[-–]\s*0\s+of\s+0/i.test(el.textContent));

  // ---- WAF / CAPTCHA (docket.py _CAPTCHA_*) ----------------------------------

  const CAPTCHA_TITLE_WORDS = ["captcha", "human verification", "verify"];
  const CAPTCHA_SELECTORS = [
    "#captcha-container", "#amzn-captcha-verify-button", "button[id*='captcha']", "iframe[src*='recaptcha']",
    "iframe[src*='hcaptcha']", ".g-recaptcha", "#captcha", "input[name='captcha']",
  ];
  const captchaState = () => {
    const title = (document.title || "").toLowerCase();
    const captcha = CAPTCHA_TITLE_WORDS.some((w) => title.includes(w)) ||
      CAPTCHA_SELECTORS.some((s) => visible(document.querySelector(s)));
    return { captcha, silent: !!document.querySelector("#challenge-container"), url: location.href };
  };

  // ---- Register of Actions page ----------------------------------------------

  const labelReady = () => !!document.querySelector(".roa-label");
  const sectionReady = (sec) => !!document.querySelector(
    `${sec} ~ .roa-section-content .roa-event-info, ${sec} ~ .roa-section-content .roa-pad-0, ` +
    `${sec} .roa-event-info, ${sec} .roa-pad-0`);
  const casePageEnd = () => /^\s*Financial Information\s*$/im.test(document.body ? document.body.innerText : "");
  const casePageSignature = () => {
    const body = document.body;
    if (!body) return null;
    const busy = !!document.querySelector('[aria-busy="true"]') ||
      Array.from(document.querySelectorAll(".k-loading-mask, md-progress-circular, md-progress-linear"))
        .some((el) => el.getClientRects().length);
    return {
      sections: document.querySelectorAll(".roa-section-header").length, busy,
      signature: body.innerText.length + ":" + body.getElementsByTagName("*").length,
    };
  };
  const labelValues = () => {
    const labels = Array.from(document.querySelectorAll(".roa-label"));
    const values = Array.from(document.querySelectorAll(".roa-value"));
    const out = {};
    labels.forEach((l, i) => {
      const k = l.innerText.trim();
      if (k && !(k in out) && values[i]) out[k] = values[i].innerText.trim();
    });
    return out;
  };
  const hearingsText = () => {
    const h = document.querySelector("#hearings");
    const section = h && h.closest("md-card, section");
    return section ? section.innerText : "";
  };
  const eventTexts = () => Array.from(document.querySelectorAll(".roa-event-info-event")).map((d) => d.innerText.trim());

  // ---- printing ----------------------------------------------------------------

  const neuterPrint = () => { window.print = function () {}; return true; };

  // Playwright's a:has-text('Print') is not CSS; match the text here instead.
  const printControls = () => {
    const byAttr = Array.from(document.querySelectorAll(
      "a[title*='rint'], button[title*='rint'], a[aria-label*='rint'], button[aria-label*='rint']"));
    const byText = Array.from(document.querySelectorAll("a, button"))
      .filter((el) => (el.textContent || "").toLowerCase().includes("print"));
    const all = Array.from(new Set([...byAttr, ...byText])).filter(visible);
    return all.map((el, n) => {
      el.setAttribute("data-prose-print", String(n));
      const label = [el.getAttribute("title"), el.getAttribute("aria-label"), el.innerText].filter(Boolean).join(" ").toLowerCase();
      return { n, label };
    });
  };

  // Centre of an element in viewport CSS pixels, for a trusted click through the debugger
  // (a scripted click carries no user activation, so a window.open it triggers is blocked).
  const rectOf = ({ attr, value }) => {
    const el = document.querySelector(`[${attr}="${value}"]`);
    if (!el) return null;
    el.scrollIntoView({ block: "center", inline: "center" });
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
  };

  // ---- documents (_docket_documents._DOCUMENTS_JS) -----------------------------

  const sectionRoot = (section) => {
    const el = document.querySelector(section);
    return el && el.matches(".roa-section-header") ? (el.closest("md-card") || el.parentElement) : el;
  };

  const documents = ({ section, stamp }) => {
    const root = sectionRoot(section);
    if (!root) return { exists: false, documents: [], ready: false };
    const documents = [];
    const seen = new Set();
    const available = /a document is available\.?\s*click here to view the document\.?/i;
    const label = (el) => [el.getAttribute("alt"), el.getAttribute("title"), el.getAttribute("aria-label"),
      ["A", "BUTTON"].includes(el.tagName) ? el.textContent : ""].filter(Boolean).join(" ");
    const scopeOf = (el) => { try { return window.angular ? window.angular.element(el).scope() : null; } catch (_) { return null; } };
    const ids = (value, path = "", out = {}, seenObjects = new Set()) => {
      if (!value || typeof value !== "object" || seenObjects.has(value)) return out;
      seenObjects.add(value);
      for (const key of Object.keys(value).sort()) {
        // Encrypted*ID values may be per-session; plain DocumentID/VersionID are stable.
        if (key.startsWith("$") || /url|token|session|expire|signature|encrypted/i.test(key)) continue;
        const v = value[key], p = path ? path + "." + key : key;
        if (/id$|key$/i.test(key) && /doc|attach|file|event/i.test(p) &&
          ["string", "number"].includes(typeof v) && String(v)) out[p] = v;
        else if (v && typeof v === "object" && path.split(".").length < 6) ids(v, p, out, seenObjects);
      }
      return out;
    };
    const add = (el, href, scope, expression, notPublic) => {
      if (seen.has(el) || Array.from(seen).some((other) => el.contains(other) || other.contains(el))) return;
      seen.add(el);
      let box = el.closest(".roa-event-info-event") || el.closest(".roa-event-info");
      // When Angular debug scopes are disabled, the visible portal Index # is an
      // independent stable event key. Use only a uniquely indexed event.
      if (!box) for (let parent = el.parentElement; parent && root.contains(parent); parent = parent.parentElement) {
        const indexes = (parent.innerText || "").match(/Index\s*#\s*\d+/gi) || [];
        if (indexes.length === 1) { box = parent; break; }
      }
      const values = {};
      if (scope && scope.event) values.event = scope.event;
      // Read the actual simple argument bindings; never invoke the click handler.
      const args = (expression.match(/onLaunchDocumentViewerEvent\((.*)\)/) || [])[1] || "";
      if (scope && scope.$eval) for (const arg of args.split(",")) {
        const key = arg.trim();
        if (/^[a-zA-Z_][\w]*(?:\.[\w]+)*$/.test(key)) {
          try { values[key] = scope.$eval(key); } catch (_) { /* binding not evaluable */ }
        }
      }
      // The parts the portal's own click handler turns into the DisplayDoc address.
      let viewer = null;
      try {
        const doc = values.doc, version = values.version, ev = values.event;
        const link = (doc.ParentLinks || []).filter((l) => String(l.ParentTypeID) === "1").pop();
        const current = !!version.IsCurrentVersion;
        const documentId = current ? version.DocumentFragments[0].EncryptedDocumentFragmentID : version.EncryptedDocumentVersionID;
        if (documentId && link && doc.DocumentTypeID) viewer = {
          document_id: documentId, node_id: link.NodeID, case_id: link.ParentID, doc_type_id: doc.DocumentTypeID.CodeID,
          is_version_id: !current, doc_type: doc.DocumentTypeID.Description || "", doc_name: doc.DocumentName || "",
          event_name: (ev && ev.Event && ev.Event.TypeId && ev.Event.TypeId.Description) || "",
        };
      } catch (_) { /* no viewer parts on this binding */ }
      const identity = ids(values);
      for (const attr of Array.from(el.attributes)) {
        if (/doc.*(?:id|key)|attach.*(?:id|key)|file.*(?:id|key)/i.test(attr.name)) identity[attr.name] = attr.value;
      }
      const filename = el.getAttribute("download") || el.getAttribute("title") ||
        (el.tagName === "A" ? el.textContent.trim() : "") || "Document";
      const token = stamp + "-" + documents.length;
      el.setAttribute("data-prose-document-handle", token);
      const eventText = box ? box.innerText : "";
      const indexes = Array.from(eventText.matchAll(/Index\s*#\s*(\d+)/gi));
      // Row layout: date, availability text, event type, optional description,
      // then Filed By/Against/Party/Created/Index # lines.
      const heading = [];
      let eventDate = "";
      for (const line of eventText.split("\n").map((s) => s.trim()).filter(Boolean)) {
        if (/^(?:Filed\s+By|Against|Party|Created)\s*:|^Index\s*#/i.test(line)) break;
        if (!eventDate && /^\d{1,2}\/\d{1,2}\/\d{4}$/.test(line)) { eventDate = line; continue; }
        if (/^(?:a\s+document\s+is|documents\s+are)\s+available|^click\s+here/i.test(line)) continue;
        heading.push(line);
      }
      const lines = eventText.split("\n").map((s) => s.trim()).filter(Boolean);
      const created = (lines.map((l) => l.match(/^Created\s*:\s*(.+)$/i)).find(Boolean) || [])[1] || "";
      const filedBy = [];
      const filedAt = lines.findIndex((l) => /^Filed\s+By\s*:/i.test(l));
      if (filedAt >= 0) for (const line of [lines[filedAt].replace(/^Filed\s+By\s*:\s*/i, ""), ...lines.slice(filedAt + 1)]) {
        if (/^(?:Against|Party|Created)\s*:|^Index\s*#/i.test(line)) break;
        if (line) filedBy.push(line.replace(/\s*;\s*$/, ""));
      }
      const officer = ((heading[0] || "").match(/\(Judicial Officer:\s*([^)]*)\)/i) || [])[1] || "";
      documents.push({
        token, href, viewer, identity, expression, filename, event_date: eventDate,
        event_created: created, event_filed_by: filedBy.join("; "), event_officer: officer.trim(),
        event_type: (heading[0] || "").replace(/\s*\(Judicial Officer:[^)]*\)\s*$/i, ""),
        event_description: heading[1] || "",
        event_text: eventText, event_index: indexes.length === 1 ? indexes[0][1] : "", section,
        unavailable: notPublic ? "restricted_by_portal" : "",
      });
    };
    for (const img of root.querySelectorAll('img[ng-click*="onLaunchDocumentViewerEvent"]')) {
      const scope = scopeOf(img);
      const ev = scope && scope.event;
      add(img, "", scope, img.getAttribute("ng-click") || "",
        img.className.includes("not-allowed") || !!(ev && ev.DocumentNotForPublicViewFlag));
    }
    for (const box of root.querySelectorAll(".roa-event-info-event")) for (const a of box.querySelectorAll("a[href]")) {
      const text = (a.textContent || "").trim().toLowerCase(), href = a.href || "";
      if (text.includes("click here") || text.includes("view the document") || /documentid/i.test(href) || /\/document\//i.test(href)) {
        add(a, /^(?:javascript:|#)/i.test(a.getAttribute("href") || "") ? "" : href,
          scopeOf(a), a.getAttribute("ng-click") || "", a.getAttribute("aria-disabled") === "true");
      }
    }
    // Match the actual accessibility wording supplied by the portal. A click can
    // live on an ancestor of the icon; read that ancestor's real binding.
    const candidates = Array.from(root.querySelectorAll("a,button,img[alt],img[title],[aria-label],[ng-click],[onclick]"));
    for (const el of candidates) {
      const text = label(el);
      const box = el.closest(".roa-event-info-event") || el.closest(".roa-event-info");
      if (!available.test(text) && !(/^click here$/i.test(text.trim()) && box && available.test(box.innerText || ""))) continue;
      const target = el.closest('a,button,[role="button"],[ng-click],[onclick]') || el;
      const scope = scopeOf(target) || scopeOf(el), ev = scope && scope.event;
      const href = target.tagName === "A" && target.getAttribute("href");
      add(target, href && !/^(?:javascript:|#)/i.test(href) ? target.href : "", scope,
        target.getAttribute("ng-click") || "", target.getAttribute("aria-disabled") === "true" ||
        target.classList.contains("not-allowed") || el.classList.contains("not-allowed") || !!(ev && ev.DocumentNotForPublicViewFlag));
    }
    for (const doc of documents) doc.event_document_count = documents.filter((d) => d.event_index && d.event_index === doc.event_index).length;
    const textCount = Array.from((root.innerText || "").matchAll(/a document is available\.?\s*click here to view the document\.?/gi)).length;
    const advertisedTargets = new Set(candidates.filter((el) => available.test(label(el)))
      .map((el) => el.closest('a,button,[role="button"],[ng-click],[onclick]') || el));
    const advertised = Math.max(textCount, advertisedTargets.size);
    const widgets = [];
    if (window.jQuery) for (const el of [root, ...root.querySelectorAll("[id]")]) {
      const data = window.jQuery(el).data() || {};
      if ((data.kendoGrid || data.kendoListView) && el.id) widgets.push(el.id);
    }
    const expansion = Array.from(root.querySelectorAll('[aria-expanded="false"][aria-controls]'))
      .filter((el) => ["A", "BUTTON"].includes(el.tagName)).map((el) => el.getAttribute("aria-controls"));
    // Recognise standard pager semantics only. Unknown Angular paging is reported
    // rather than guessed at and declared complete. An Angular Material pager
    // (md-content.md-pagination with selectPage buttons) is walked by the
    // material pager only when it is the section's single pager and there is no
    // Kendo widget to page as well.
    const materialNavs = Array.from(root.querySelectorAll("md-content.md-pagination"));
    const material = materialNavs.length === 1 && widgets.length === 0 &&
      materialNavs[0].querySelectorAll('button[ng-click^="selectPage("]').length > 0;
    const unknown = Array.from(root.querySelectorAll("[ng-click]")).some((el) =>
      !el.closest(".k-pager-wrap") && !el.matches('img[ng-click*="onLaunchDocumentViewerEvent"]') &&
      !(material && el.closest("md-content.md-pagination") && /^selectPage\(/.test(el.getAttribute("ng-click"))) &&
      /page|loadmore|load.more|showmore|show.more/i.test(el.getAttribute("ng-click")));
    const repeats = [];
    if (window.angular) for (const el of root.querySelectorAll("[ng-repeat]")) {
      const expr = el.getAttribute("ng-repeat") || "";
      const m = expr.match(/\bin\s+([\w.$]+)/);
      if (m) {
        try {
          const sc = window.angular.element(el).scope(), value = sc.$eval(m[1]);
          if (Array.isArray(value) && /limitTo|filter.*page|currentPage/i.test(expr)) repeats.push(value.length);
        } catch (_) { /* scope not readable */ }
      }
    }
    // The portal's own event total for this section (roaSection.eventInfo.Count),
    // so a page that shows fewer events than the case has is never called complete.
    let eventTotal = null;
    try {
      const content = root.matches("md-card") && root.querySelector("md-card-content");
      const info = content && window.angular.element(content).scope().roaSection.eventInfo;
      if (info && Number.isInteger(info.Count)) eventTotal = info.Count;
    } catch (_) { /* no event total */ }
    const eventRows = root.querySelectorAll(".roa-event-info-event").length;
    return {
      exists: true, documents, advertised, widgets, expansion, material_pager: material, event_total: eventTotal,
      event_rows: eventRows, unknown_pagination: unknown || repeats.length > 0,
      ready: !!root.querySelector(".roa-event-info, .roa-event-info-event, .roa-pad-0"),
      busy: root.getAttribute("aria-busy") === "true",
    };
  };

  const expandSection = ({ section, id }) => {
    const root = sectionRoot(section);
    const control = root && Array.from(root.querySelectorAll("[aria-controls]"))
      .find((el) => el.getAttribute("aria-controls") === id && el.getAttribute("aria-expanded") === "false");
    if (control) control.click();
  };

  const expansionDone = ({ section, id }) => {
    const root = sectionRoot(section), target = document.getElementById(id);
    const closed = root && Array.from(root.querySelectorAll("[aria-controls]")).some((el) =>
      el.getAttribute("aria-controls") === id && el.getAttribute("aria-expanded") === "false");
    return !!(!closed && target && target.getAttribute("aria-busy") !== "true" &&
      (target.matches(".roa-event-info, .roa-event-info-event, .roa-pad-0") ||
        target.querySelector(".roa-event-info, .roa-event-info-event, .roa-pad-0")));
  };

  const sectionLoaded = (section) => {
    const root = sectionRoot(section);
    return !!(root && root.getAttribute("aria-busy") !== "true" &&
      root.querySelector(".roa-event-info, .roa-event-info-event, .roa-pad-0"));
  };
  const pagerRendered = (section) => {
    const root = sectionRoot(section);
    return !!root && !!root.querySelector("md-content.md-pagination");
  };
  const kendoViewCount = (id) => {
    const root = document.getElementById(id), data = window.jQuery && root && window.jQuery(root).data();
    const w = data && (data.kendoGrid || data.kendoListView);
    return w && w.dataSource ? w.dataSource.view().length : null;
  };

  // ---- Angular Material pager of the Case Events list --------------------------

  function materialDom(section) {
    const root = sectionRoot(section);
    const navs = root ? Array.from(root.querySelectorAll("md-content.md-pagination")) : [];
    const rows = root ? Array.from(root.querySelectorAll(".roa-event-info-event")) : [];
    const buttons = navs.length === 1 ? Array.from(navs[0].querySelectorAll("button[ng-click]")) : [];
    const numbered = buttons.filter((b) => b.getAttribute("ng-click") === "selectPage(page.number)");
    const active = numbered.filter((b) => b.classList.contains("md-primary"));
    const next = buttons.find((b) => b.getAttribute("ng-click") === "selectPage(page + 1)");
    // The events' own Index # numbers: a page cannot hold the previous page's events.
    const eventIds = rows.map((r) => ((r.innerText || "").match(/Index\s*#\s*(\d+)/i) || [])[1] || "").join(",");
    let hash = 5381;
    for (const ch of rows.map((r) => r.innerText).join("|")) hash = ((hash * 33) ^ ch.charCodeAt(0)) >>> 0;
    // The portal's own record of the page it is showing: the rows on screen must
    // be the events of that page, or the pager is mid-render (index moves first).
    let dataPage = null, dataEvents = null, dataTotal = null;
    try {
      const content = root && root.matches("md-card") && root.querySelector("md-card-content");
      const info = content && window.angular.element(content).scope().roaSection.eventInfo;
      if (info && Array.isArray(info.Events)) { dataPage = info.CurrentPage; dataEvents = info.Events.length; }
      if (info && Number.isInteger(info.Count)) dataTotal = info.Count;
    } catch (_) { /* no portal event info */ }
    const st = {
      navs: navs.length, rows: rows.length, data_page: dataPage, data_events: dataEvents, data_total: dataTotal,
      numbers: numbered.map((b) => Number(b.textContent.trim())),
      index: active.length === 1 ? Number(active[0].textContent.trim()) : null,
      next: !!next && !next.disabled && next.getAttribute("aria-disabled") !== "true",
      busy: !!root && (root.getAttribute("aria-busy") === "true" || !!root.querySelector('[aria-busy="true"]')),
      signature: rows.length + ":" + hash, event_ids: eventIds.replace(/,/g, "") ? eventIds : "",
    };
    return { st, next };
  }
  const materialState = ({ section }) => materialDom(section).st;
  const materialNext = ({ section }) => {
    const { st, next } = materialDom(section);
    if (!next || !st.next) return false;
    next.click();
    return true;
  };
  const materialReady = ({ section, target, previous, expected, previousIds }) => {
    const { st } = materialDom(section);
    return !st.busy && st.index === target && st.rows > 0 && st.signature !== previous &&
      (st.data_page === null || (st.data_page === target && st.data_events === st.rows)) &&
      (expected == null || st.rows === expected) &&
      (!st.event_ids || st.event_ids !== previousIds);
  };

  // ---- document bytes ------------------------------------------------------------

  const viewerSources = () => Array.from(document.querySelectorAll("embed[src], object[data], iframe[src]"))
    .map((el) => el.src || el.data).filter((url) => url && /^(https?:|blob:)/i.test(url));

  // An authenticated same-origin GET with the browser session (Playwright's ctx.request.get).
  const fetchBytes = async ({ url, timeoutMs }) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs || 45000);
    try {
      const response = await fetch(url, { credentials: "include", redirect: "follow", signal: controller.signal });
      const bytes = new Uint8Array(await response.arrayBuffer());
      let binary = "";
      for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      const h = (name) => response.headers.get(name) || "";
      return {
        status: response.status, url: response.url, b64: btoa(binary),
        headers: {
          "content-type": h("content-type"), "content-disposition": h("content-disposition"),
          "content-length": h("content-length"), "content-encoding": h("content-encoding"),
        },
      };
    } finally {
      clearTimeout(timer);
    }
  };

  window.__proSePortal = {
    state, settled, discover, expand, nav, ready, clean, cardGrid, casesReady,
    formReady, clearFields, setCombo, fill, enabledVisible, isVisible, exists, clickSelector, loadingPresent,
    resultsPresent, validationMessages, noResults, captchaState,
    labelReady, sectionReady, casePageEnd, casePageSignature, labelValues, hearingsText, eventTexts,
    neuterPrint, printControls, rectOf,
    documents, expandSection, expansionDone, sectionLoaded, pagerRendered, kendoViewCount,
    materialState, materialNext, materialReady, viewerSources, fetchBytes,
  };
})();
