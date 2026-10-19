// The two jobs a saved search can run, ported from ProductionDocketSearcher.run
// and .print_dockets: a change-detecting run, and "save every docket and all
// accessible original filings". Results go to IndexedDB and the chosen folder.
import {
  BrowserUnavailableError, DocketError, IncompleteCollectionError, PortalError,
  SearchAbortedError, StorageError,
} from "./errors.js";
import { diffCase } from "./diff.js";
import { CaseFileIndex, Tree, hasDocketPdf, saveDocket } from "./files.js";
import { FilingBatch } from "./filings.js";
import { sanitize } from "./names.js";
import { normalise } from "./parse.js";
import { ResultCollector } from "./collector.js";
import { Portal } from "./portal.js";
import { runParallel } from "./parallel.js";

const now = () => new Date().toISOString();
const tick = (cb, phase, done, total, current = "") => cb({ phase, done, total, current });

/** Submit the search and collect every result row; sets portal.rows for the case pages. */
async function searchPortal(portal, params, onProgress) {
  const submitted = await portal.submitSearch(params);
  if (submitted.empty) return { rows: [], issue: null };
  const collector = new ResultCollector(portal, { onProgress: (n) => tick(onProgress, "search", n, 0) });
  const collection = await collector.collect();
  portal.rows = new Map(collection.rows.map((r) => [r.case_number, r]));
  return collection;
}

export class Engine {
  /**
   * @param {object} o
   * @param {import("./db.js").Db} o.db
   * @param {() => FileSystemDirectoryHandle|null} o.root   chosen output folder (needed to save files)
   * @param {() => boolean} o.stop
   * @param {(event: object) => void} o.notify
   * @param {[number, number]} [o.delayRange]
   * @param {number} [o.workers]  portal windows reading cases at the same time
   */
  constructor({ db, root, stop, notify, delayRange = [5, 10], workers = 1 }) {
    Object.assign(this, { db, root, stop, notify, delayRange, workers });
  }

  portal() { return new Portal({ delayRange: this.delayRange, stop: this.stop, notify: this.notify }); }

  checkStop() { if (this.stop()) throw new SearchAbortedError(); }

  async finishRun(runId, status, seen, changes, error = "") {
    const run = await this.db.run(runId);
    Object.assign(run, { finished_at: now(), status, cases_seen: seen, changes_found: changes, error });
    await this.db.put("runs", run);
    return run;
  }

  /** Stores the case as just seen and records its differences; returns how many. */
  async storeCase(searchId, runId, detail, baseline) {
    const next = normalise(detail);
    const stamp = now();
    const old = await this.db.caseOf(searchId, detail.case_number);
    const diffs = diffCase(old, next, detail.case_number, baseline);
    await this.db.put("cases", {
      ...(old ? { id: old.id } : {}), search_id: searchId, case_number: detail.case_number, ...next,
      first_seen_at: old ? old.first_seen_at : stamp, last_seen_at: stamp,
    });
    for (const d of diffs) await this.db.add("changes", { run_id: runId, case_number: detail.case_number, ...d, detected_at: stamp });
    return diffs.length;
  }

  /** Execute the search, store every case seen, and diff against the previous run. */
  async run(searchId, onProgress = () => {}) {
    const search = await this.db.search(searchId);
    if (!search) throw new DocketError("search_not_found");
    const portal = this.portal();
    await portal.connect(); // BrowserUnavailableError here records nothing
    const runId = await this.db.add("runs", {
      search_id: searchId, started_at: now(), finished_at: null, status: "running", cases_seen: 0, changes_found: 0, error: "",
    });
    let seen = 0, changes = 0;
    const detailFailures = [];
    try {
      this.checkStop();
      tick(onProgress, "search", 0, 0);
      const collection = await searchPortal(portal, search.params, onProgress);
      const numbers = collection.rows.map((r) => r.case_number);
      const total = numbers.length;
      tick(onProgress, "search", total, total);
      const baseline = !(await this.db.hasCompleteRun(searchId));
      let started = 0;
      await runParallel({
        portal, items: numbers, workers: this.workers, stop: this.stop,
        handle: async (worker, number) => {
          worker.checkStop();
          tick(onProgress, "case", started, total, number);
          started += 1;
          let detail;
          try { detail = await worker.fetchCase(number); } catch (error) {
            if (!(error instanceof PortalError)) throw error;
            if (collection.issue) { detailFailures.push(number); return; }
            throw new PortalError(`${number}: ${error.message}`);
          }
          changes += await this.storeCase(searchId, runId, detail, baseline);
          seen += 1;
        },
      });
      tick(onProgress, "case", total, total);
      this.checkStop();
      if (collection.issue) {
        const { scope, page, diagnostics } = collection.issue;
        let { reason } = collection.issue;
        if (detailFailures.length) reason += ";case_fetch_failed=" + detailFailures.join(",");
        throw new IncompleteCollectionError(scope, page, reason, { diagnostics });
      }
    } catch (error) {
      if (error instanceof SearchAbortedError) { await this.finishRun(runId, "aborted", seen, changes); throw error; }
      if (error instanceof IncompleteCollectionError) {
        const run = await this.finishRun(runId, "failed", seen, changes, error.message);
        throw new IncompleteCollectionError(error.scope, error.page, error.reason, { run, diagnostics: error.diagnostics });
      }
      await this.finishRun(runId, "failed", seen, changes, error.message || String(error));
      throw error;
    } finally {
      portal.close();
    }
    const run = await this.finishRun(runId, "complete", seen, changes);
    search.last_run_at = now();
    await this.db.put("searches", search);
    return run;
  }

  /** Save the Register of Actions PDF and every accessible original filing of every matching case. */
  async printDockets(searchId, onProgress = () => {}) {
    const search = await this.db.search(searchId);
    if (!search) throw new DocketError("search_not_found");
    const handle = this.root();
    if (!handle) throw new StorageError("root_not_found");
    const tree = new Tree(handle);
    const portal = this.portal();
    await portal.connect();
    let saved = 0, failed = 0, present = 0, casesFound = 0;
    const failures = [];
    const filings = new FilingBatch(tree, new CaseFileIndex(tree));
    let collection = { rows: [], issue: null };
    const d = new Date();
    const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; // local date: a file name for the human
    const result = (complete) => ({
      search_id: searchId, saved, failed, finished_at: now(), filings: filings.report(complete),
      already_present: present, failures, cases_found: casesFound,
    });
    try {
      this.checkStop();
      collection = await searchPortal(portal, search.params, onProgress);
      const total = casesFound = collection.rows.length;
      let started = 0;
      await runParallel({
        portal, items: collection.rows, workers: this.workers, stop: this.stop,
        handle: async (worker, row) => {
          const number = row.case_number;
          worker.checkStop();
          tick(onProgress, "download", started, total, number);
          started += 1;
          const clean = sanitize(number);
          const folder = [`Case No. ${clean}`]; // the original engine's case tree
          const info = { county: row.location, caption: row.style, source_url: row.data_url };
          if (await hasDocketPdf(tree, folder)) present += 1;
          else {
            try {
              const data = await worker.printDocket(number);
              const docket = await saveDocket(tree, folder, `${today} Case No. ${clean} Docket.pdf`, data);
              if (docket) {
                saved += 1;
                await filings.indexDocket(number, info, docket.path, docket.sha256);
              }
            } catch (error) {
              if (!(error instanceof PortalError || error instanceof BrowserUnavailableError)) throw error;
              failed += 1;
              failures.push({ case_number: number, reason: error.message || error.name });
            }
          }
          // Independent resume: existing dockets never suppress discovery.
          await filings.process(worker, number, folder, info, onProgress);
        },
      });
      tick(onProgress, "download", total, total);
      this.checkStop();
    } catch (error) {
      if (error instanceof DocketError) error.printResult = result(false);
      throw error;
    } finally {
      portal.close();
    }
    const final = result(!collection.issue);
    if (collection.issue) {
      const { scope, page, reason, diagnostics } = collection.issue;
      throw new IncompleteCollectionError(scope, page, reason, { printResult: final, diagnostics });
    }
    if (filings.paginationError) {
      const e = filings.paginationError;
      throw new IncompleteCollectionError(e.scope, e.page, e.reason, { printResult: final, diagnostics: e.diagnostics });
    }
    if (filings.issues.length) {
      const first = filings.issues[0];
      throw new IncompleteCollectionError(first.scope || "documents", first.page || 1, first.reason, { printResult: final });
    }
    return final;
  }
}

