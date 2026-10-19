// The extension's UI and job runner. All portal work happens in lib/; this page
// parses input, starts one job at a time, renders progress and results.
import { Db } from "./lib/db.js";
import { Engine } from "./lib/engine.js";
import { describeChange } from "./lib/diff.js";
import { CASE_STATUSES, validateSearch } from "./lib/parse.js";
import { IncompleteCollectionError, SearchAbortedError } from "./lib/errors.js";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const FIELDS = ["bar_number", "case_number", "last_name", "first_name", "start_date", "end_date", "dob_from", "dob_to", "status"];
const MODE_LABEL = { attorney: "Attorney", case_number: "Case number", party: "Party", date_range: "Date range" };

// A running record of what the job did and every error, so a failure can be copied and sent.
const logLines = [];
function log(text) {
  logLines.push(`${new Date().toLocaleTimeString()}  ${text}`);
  if (logLines.length > 500) logLines.shift();
  $("log").textContent = logLines.join("\n");
  $("log").scrollTop = $("log").scrollHeight;
}
window.addEventListener("error", (e) => log(`ERROR ${e.message} (${e.filename}:${e.lineno})`));
window.addEventListener("unhandledrejection", (e) => log(`ERROR ${e.reason?.stack || e.reason}`));
$("copyLog").addEventListener("click", () => navigator.clipboard.writeText(logLines.join("\n")));
$("clearLog").addEventListener("click", () => { logLines.length = 0; $("log").textContent = ""; });

let db, root = null, stopRequested = false, busy = false, editingId = null, openSearch = null, openRun = null;

// ---- start up ------------------------------------------------------------------------

async function init() {
  db = await Db.open();
  try { $("workers").value = localStorage.getItem("prose-workers") || "3"; } catch { /* storage unavailable */ }
  $("statuses").innerHTML = CASE_STATUSES.map(([label]) => `<option value="${esc(label)}">`).join("");
  root = (await db.loadRoot()) || null;
  await refreshFolder();
  syncModeFields();
  await renderSearches();
}

// ---- output folder ---------------------------------------------------------------------

async function refreshFolder() {
  $("folderName").textContent = root ? root.name : "None chosen";
  const granted = root ? (await root.queryPermission({ mode: "readwrite" })) === "granted" : false;
  $("grantFolder").hidden = !root || granted;
  if (root && !granted) $("folderName").textContent = `${root.name} (access needs to be allowed again)`;
}

$("chooseFolder").addEventListener("click", async () => {
  try {
    root = await showDirectoryPicker({ mode: "readwrite", id: "prose-docket" });
    await db.saveRoot(root);
  } catch (error) {
    if (error.name !== "AbortError") alert(`Could not use that folder: ${error.message}`);
  }
  await refreshFolder();
});

$("grantFolder").addEventListener("click", async () => {
  if (root) await root.requestPermission({ mode: "readwrite" });
  await refreshFolder();
});

// ---- search form -------------------------------------------------------------------------

function syncModeFields() {
  const mode = $("mode").value;
  for (const el of document.querySelectorAll("[data-for]")) el.hidden = !el.dataset.for.split(" ").includes(mode);
}
$("mode").addEventListener("change", syncModeFields);

function readForm() {
  const params = { mode: $("mode").value };
  for (const f of FIELDS) params[f] = $(f).value.trim();
  for (const f of ["start_date", "end_date", "dob_from", "dob_to"]) params[f] = params[f] || null;
  return {
    label: $("label").value, params, tracked_party: $("tracked_party").value.trim(),
    tracked_party_role: $("tracked_party_role").value,
  };
}

function fillForm(search) {
  $("label").value = search?.label || "";
  $("mode").value = search?.params.mode || "attorney";
  for (const f of FIELDS) $(f).value = search?.params[f] || "";
  $("tracked_party").value = search?.tracked_party || "";
  $("tracked_party_role").value = search?.tracked_party_role || "";
  syncModeFields();
}

function setEditing(search) {
  editingId = search ? search.id : null;
  $("formTitle").textContent = search ? `Edit “${search.label}”` : "New saved search";
  $("save").textContent = search ? "Update search" : "Save search";
  $("cancelEdit").hidden = !search;
  fillForm(search);
}
$("cancelEdit").addEventListener("click", () => setEditing(null));

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const value = readForm();
  try { validateSearch(value.label, value.params); } catch (error) {
    $("formError").hidden = false;
    $("formError").textContent = `Check the “${error.field}” field.`;
    return;
  }
  $("formError").hidden = true;
  if (editingId) {
    const old = await db.search(editingId);
    await db.put("searches", { ...old, label: value.label.trim(), params: value.params, tracked_party: value.tracked_party, tracked_party_role: value.tracked_party_role });
  } else {
    await db.add("searches", {
      label: value.label.trim(), params: value.params, tracked_party: value.tracked_party,
      tracked_party_role: value.tracked_party_role, created_at: new Date().toISOString(), last_run_at: null,
    });
  }
  setEditing(null);
  await renderSearches();
});

// ---- search list -----------------------------------------------------------------------------

function summary(params) {
  const bits = [MODE_LABEL[params.mode]];
  const main = { attorney: params.bar_number, case_number: params.case_number, party: `${params.last_name}, ${params.first_name}` }[params.mode];
  if (main) bits.push(main);
  if (params.start_date || params.end_date) bits.push(`filed ${params.start_date || "…"} to ${params.end_date || "…"}`);
  if (params.status) bits.push(params.status);
  return bits.join(" · ");
}

async function renderSearches() {
  const searches = await db.searches();
  $("searches").innerHTML = searches.length ? searches.map((s) => `
    <div class="search" data-id="${s.id}">
      <div><strong>${esc(s.label)}</strong> <span class="muted">${esc(summary(s.params))}</span></div>
      <div class="muted">Last complete run: ${s.last_run_at ? esc(new Date(s.last_run_at).toLocaleString()) : "never (the first run is the baseline)"}</div>
      <div class="actions">
        <button data-act="run" ${busy ? "disabled" : ""}>Run &amp; detect changes</button>
        <button data-act="print" ${busy || !root ? "disabled" : ""}>Save dockets &amp; filings</button>
        <button data-act="show">Runs &amp; cases</button>
        <button data-act="edit" ${busy ? "disabled" : ""}>Edit</button>
        <button data-act="delete" class="danger" ${busy ? "disabled" : ""}>Delete</button>
      </div>
    </div>`).join("") : '<p class="muted">None yet.</p>';
}

$("searches").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-act]");
  if (!button) return;
  const id = Number(button.closest(".search").dataset.id);
  const search = await db.search(id);
  switch (button.dataset.act) {
    case "run": return startJob("run", search);
    case "print": return startJob("print", search);
    case "show": return showDetail(id);
    case "edit": setEditing(search); return window.scrollTo({ top: 0, behavior: "smooth" });
    case "delete":
      if (confirm(`Delete “${search.label}” and its runs, cases and changes? Saved files are not touched.`)) {
        await db.deleteSearch(id);
        if (openSearch === id) $("detail").hidden = true;
        await renderSearches();
      }
  }
});

// ---- jobs ------------------------------------------------------------------------------------------

const PHASE = { search: "Searching", case: "Reading case", download: "Saving case", document: "Saving filing" };

let lastLogged = "";
function onProgress({ phase, done, total, current }) {
  const key = `${phase}|${current}`;
  if (key !== lastLogged) { lastLogged = key; log(`${phase}${current ? ` ${current}` : ""} ${total ? `${done}/${total}` : done || ""}`); }
  $("jobLine").textContent = `${PHASE[phase] || phase}${current ? `: ${current}` : ""}${total ? ` (${done}/${total})` : done ? ` (${done} found)` : ""}`;
  $("jobBar").max = total || 1;
  $("jobBar").value = total ? done : 0;
}

async function startJob(kind, search) {
  if (busy) return;
  if (kind === "print" && !root) return alert("Choose an output folder first.");
  if (kind === "print" && (await root.queryPermission({ mode: "readwrite" })) !== "granted") {
    if ((await root.requestPermission({ mode: "readwrite" })) !== "granted") return alert("Folder access was not allowed.");
    await refreshFolder();
  }
  busy = true; stopRequested = false;
  log(`START ${kind} “${search.label}” folder=${root ? root.name : "none"}`);
  $("job").hidden = false; $("resultBox").hidden = true;
  $("jobTitle").textContent = `${kind === "run" ? "Running" : "Saving dockets & filings for"} “${search.label}”`;
  $("jobLine").textContent = "Starting…"; $("jobBar").value = 0;
  await renderSearches();
  const workers = Math.max(1, Math.min(6, Math.floor(Number($("workers").value)) || 1));
  try { localStorage.setItem("prose-workers", String(workers)); } catch { /* storage unavailable */ }
  log(`workers=${workers}`);
  let captchas = 0; // several windows can be waiting on a CAPTCHA at once
  const engine = new Engine({
    db, root: () => root, stop: () => stopRequested, workers,
    notify: (e) => {
      log(`event ${e.type}`);
      if (e.type === "captcha") captchas += 1;
      if (e.type === "captcha-cleared") captchas = Math.max(0, captchas - 1);
      $("captcha").hidden = captchas === 0;
    },
  });
  try {
    if (kind === "run") showRun(await engine.run(search.id, onProgress));
    else showPrint(await engine.printDockets(search.id, onProgress), null);
  } catch (error) {
    log(`FINISHED WITH ${error.name}: ${error.message}\n${error.stack || ""}`);
    if (error.printResult) log(`partial result: ${JSON.stringify({ ...error.printResult, filings: { ...error.printResult.filings, documents: undefined } })}`);
    if (error instanceof SearchAbortedError) {
      if (kind === "print" && error.printResult) showPrint(error.printResult, "Stopped. What was saved stays on disk.");
      else showMessage("Stopped.", "Cases already stored are kept; the run is recorded as aborted.");
    } else if (error instanceof IncompleteCollectionError) {
      if (error.printResult) showPrint(error.printResult, `Incomplete: ${error.message}`);
      else showMessage("Incomplete collection", `${error.message}. Nothing was marked as a complete baseline.`);
    } else {
      if (error.printResult) showPrint(error.printResult, `${error.name}: ${error.message}`);
      else showMessage(error.name || "Error", error.message || String(error));
    }
  } finally {
    busy = false; $("job").hidden = true; $("captcha").hidden = true;
    await renderSearches();
    if (openSearch) await showDetail(openSearch);
  }
}

$("stop").addEventListener("click", () => { stopRequested = true; $("jobLine").textContent = "Stopping…"; });

// ---- results -------------------------------------------------------------------------------------------

function showMessage(title, body) {
  $("resultBox").hidden = false;
  $("resultTitle").textContent = title;
  $("result").innerHTML = `<p>${esc(body)}</p>`;
}

function showRun(run) {
  $("resultBox").hidden = false;
  $("resultTitle").textContent = "Run complete";
  $("result").innerHTML = `<p>${run.cases_seen} case(s) read, <strong>${run.changes_found}</strong> change(s) found.</p>` +
    (run.changes_found === 0 && run.cases_seen ? '<p class="muted">If this was the first run of the search it is the baseline: changes are reported from the next run.</p>' : "");
}

function showPrint(result, note) {
  log(`print result: ${result.cases_found} cases, dockets saved ${result.saved}/failed ${result.failed}/present ${result.already_present}, filings ${JSON.stringify({ ...result.filings, documents: undefined, issues: result.filings.issues.slice(0, 5) })}, failures ${JSON.stringify(result.failures.slice(0, 5))}`);
  const f = result.filings;
  $("resultBox").hidden = false;
  $("resultTitle").textContent = note ? "Saved dockets & filings — not complete" : "Saved dockets & filings";
  const issues = f.issues.map((i) => `<tr><td>${esc(i.case_number)}</td><td>${esc(i.scope)}</td><td>${esc(i.reason)}</td></tr>`).join("");
  const failures = result.failures.map((x) => `<tr><td>${esc(x.case_number)}</td><td colspan="2">${esc(x.reason)}</td></tr>`).join("");
  $("result").innerHTML = `${note ? `<p class="bad">${esc(note)}</p>` : ""}
    <p>${result.cases_found} case(s) found. Dockets: <strong>${result.saved}</strong> saved, ${result.already_present} already present, ${result.failed} failed.</p>
    <p>Filings: <strong>${f.discovered}</strong> found — ${f.saved} saved, ${f.already_present} already present, ${f.unavailable} restricted by the portal, ${f.failed} failed.
    ${f.complete ? '<span class="ok">Complete.</span>' : '<span class="bad">Not verified complete.</span>'}</p>
    ${issues || failures ? `<table><tr><th>Case</th><th>Where</th><th>Reason</th></tr>${failures}${issues}</table>` : ""}`;
}

async function showDetail(searchId) {
  openSearch = searchId;
  const search = await db.search(searchId);
  if (!search) { $("detail").hidden = true; return; }
  $("detail").hidden = false;
  $("detailTitle").textContent = search.label;
  const runs = await db.runs(searchId);
  $("runs").innerHTML = runs.length ? `<table><tr><th>Started</th><th>Status</th><th>Cases</th><th>Changes</th><th></th></tr>${runs.map((r) =>
    `<tr><td>${esc(new Date(r.started_at).toLocaleString())}</td><td class="${r.status === "complete" ? "ok" : r.status === "failed" ? "bad" : ""}">${esc(r.status)}${r.error ? `<div class="muted">${esc(r.error)}</div>` : ""}</td>
     <td>${r.cases_seen}</td><td>${r.changes_found}</td><td><button data-run="${r.id}">Show changes</button></td></tr>`).join("")}</table>` : '<p class="muted">No runs yet.</p>';
  const cases = await db.cases(searchId);
  $("cases").innerHTML = cases.length ? `<table><tr><th>Case</th><th>Style</th><th>Type</th><th>Status</th><th>Filed</th><th>Location</th><th>Judge</th><th>Events</th></tr>${cases.map((c) =>
    `<tr><td>${esc(c.case_number)}</td><td>${esc(c.style)}</td><td>${esc(c.case_type)}</td><td>${esc(c.status)}</td><td>${esc(c.filed_date)}</td><td>${esc(c.location)}</td><td>${esc(c.judge)}</td><td>${JSON.parse(c.events_json || "[]").length}</td></tr>`).join("")}</table>` : '<p class="muted">No cases stored.</p>';
  if (openRun && runs.some((r) => r.id === openRun)) await showChanges(openRun); else $("changes").innerHTML = '<p class="muted">Select a run.</p>';
}

async function showChanges(runId) {
  openRun = runId;
  const changes = await db.changes(runId);
  $("changes").innerHTML = changes.length ? `<table><tr><th>Case</th><th>Change</th><th>When</th></tr>${changes.map((c) =>
    `<tr><td>${esc(c.case_number)}</td><td>${esc(describeChange(c))}</td><td>${esc(new Date(c.detected_at).toLocaleString())}</td></tr>`).join("")}</table>` : '<p class="muted">This run found no changes.</p>';
}

$("runs").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-run]");
  if (button) showChanges(Number(button.dataset.run));
});

init().catch((error) => showMessage("Could not start", error.message || String(error)));
