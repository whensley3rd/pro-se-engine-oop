// Filing downloads for one search's cases, ported from _docket_files._FilingBatch.
// Each case's documents are discovered, verified against the manifest, downloaded
// when missing, catalogued in Case File Index.csv, and every failed filing gets
// one more try once its case is done.
import {
  BrowserUnavailableError, CaptchaUnsolvedError, IncompleteCollectionError, PortalError, SearchAbortedError, StorageError,
} from "./errors.js";
import { CaseFileStore } from "./files.js";
import { downloadDocument, iterCase } from "./documents.js";

const nowUtc = () => new Date().toISOString().replace(/\.\d+Z$/, "+00:00");

export class FilingBatch {
  // `iter` and `download` default to the real portal readers; tests pass fakes.
  constructor(tree, index, { iter = iterCase, download = downloadDocument } = {}) {
    this.tree = tree;
    this.index = index;
    this.iter = iter;
    this.download = download;
    this.results = new Map(); // `${case}|${identity}` -> FilingDocumentResult
    this.issues = [];
    this.paginationError = null;
  }

  row(caseNumber, info, category, pathParts, sha256, event = {}) {
    return {
      CaseNumber: caseNumber, County: info.county, Caption: info.caption, Category: category,
      DownloadedDateTime: nowUtc(), SourceUrl: info.source_url, LocalPath: pathParts.join("/"), SHA256: sha256, ...event,
    };
  }

  /** Catalogue a docket PDF just saved. A failed write is a discovery issue. */
  async indexDocket(caseNumber, info, pathParts, sha256) {
    if (!this.index) return;
    try {
      await this.index.append(this.row(caseNumber, info, "Docket", pathParts, sha256, { Description: "Register of Actions" }));
    } catch (error) {
      if (!(error instanceof StorageError)) throw error;
      this.issues.push({ case_number: caseNumber, reason: error.message, scope: "index", page: 1 });
    }
  }

  /** Catalogue a saved or moved document once; retried on later runs until it succeeds. */
  async indexDocument(store, info, doc, entry) {
    if (!this.index || (entry.indexed ?? true)) return entry;
    await this.index.append(this.row(
      store.caseNumber, info, doc.section === "#hearings" ? "Hearing" : "Case Event",
      [...store.folder, ...entry.saved_filename.split("/")], entry.sha256, {
        EventDate: doc.event_date, EventIndex: doc.event_index,
        Description: doc.title ? doc.title.slice(11) : entry.original_filename || doc.filename,
        CreatedDateTime: doc.created, JudicialOfficer: doc.officer, FilingParty: doc.filed_by,
      }));
    const indexed = { ...entry, indexed: true };
    await store.record(doc.identity, indexed);
    return indexed;
  }

  async process(portal, caseNumber, folder, info, onProgress = () => {}) {
    const seen = new Set();
    const firstIssue = this.issues.length;
    try {
      await CaseFileStore.with(this.tree, folder, caseNumber, async (store) => {
        await store.discovery("running");
        try {
          await this.collectCase(portal, store, caseNumber, seen, info, onProgress);
        } catch (error) {
          if (error instanceof IncompleteCollectionError) {
            this.paginationError = this.paginationError || error;
            this.issues.push({ case_number: caseNumber, reason: error.reason, scope: error.scope, page: error.page, diagnostics: error.diagnostics });
          } else if (error instanceof SearchAbortedError || error instanceof CaptchaUnsolvedError) {
            const aborted = error instanceof SearchAbortedError;
            this.issues.push({ case_number: caseNumber, reason: aborted ? "cancelled" : "captcha_unsolved", scope: "documents", page: 1 });
            await store.discovery(aborted ? "cancelled" : "incomplete", this.issues.slice(firstIssue), seen.size);
            throw error;
          } else if (error instanceof PortalError || error instanceof StorageError || error instanceof BrowserUnavailableError) {
            this.issues.push({ case_number: caseNumber, reason: error.message, scope: "documents", page: 1 });
          } else {
            this.issues.push({ case_number: caseNumber, reason: `${error.name}:${error.message}`, scope: "documents", page: 1 });
            await store.discovery("incomplete", this.issues.slice(firstIssue), seen.size);
            throw error;
          }
        }
        const failed = [...this.results.values()].some((d) => d.case_number === caseNumber && d.status === "failed");
        await store.discovery(this.issues.length > firstIssue || failed ? "incomplete" : "complete", this.issues.slice(firstIssue), seen.size);
      });
    } catch (error) {
      if (!(error instanceof StorageError)) throw error;
      this.issues.push({ case_number: caseNumber, reason: error.message, scope: "documents", page: 1 });
    }
  }

  async collectCase(portal, store, caseNumber, seen, info, onProgress) {
    const failedOnce = [];
    const handle = async (doc, retry = false) => {
      portal.checkStop();
      let status = "failed", entry = {}, error = "";
      try {
        entry = (await store.verified(doc.identity)) || {};
        if (Object.keys(entry).length) {
          entry = await store.rename(doc, entry);
          status = "already_present";
        } else if (doc.unavailable) {
          status = "unavailable"; error = doc.unavailable;
        } else {
          const payload = await this.download(portal, doc);
          entry = await store.save(doc, payload);
          status = "saved";
        }
      } catch (e) {
        if (!(e instanceof PortalError || e instanceof StorageError)) throw e;
        error = e.message;
      }
      if (Object.keys(entry).length && (status === "saved" || status === "already_present")) {
        try { entry = await this.indexDocument(store, info, doc, entry); } catch (e) {
          // the file is saved; only its catalogue row is missing
          if (!(e instanceof StorageError)) throw e;
          this.issues.push({ case_number: caseNumber, reason: e.message, scope: "index", page: 1 });
        }
      }
      if (status === "unavailable" || status === "failed") {
        await store.record(doc.identity, { status, original_filename: doc.filename, saved_filename: "", size: 0, sha256: "", error });
      }
      this.results.set(`${caseNumber}|${doc.identity}`, {
        case_number: caseNumber, document_id: doc.identity, original_filename: entry.original_filename || doc.filename,
        status, saved_path: entry.saved_filename ? [...store.folder, ...entry.saved_filename.split("/")].join("/") : "",
        size: entry.size || 0, sha256: entry.sha256 || "", error,
      });
      if (status === "failed" && !retry) failedOnce.push(doc);
    };

    for await (const doc of this.iter(portal, caseNumber)) {
      portal.checkStop();
      if (!doc.identity) throw new PortalError("missing_stable_document_identity");
      if (seen.has(doc.identity)) continue;
      seen.add(doc.identity);
      onProgress({ phase: "document", done: this.results.size, total: 0, current: `${caseNumber}: ${doc.filename}` });
      await handle(doc);
    }
    // A transient block (the portal's bot check) should not leave a filing behind:
    // try each failed one once more now that the case is done.
    for (const doc of failedOnce) {
      portal.checkStop();
      await handle(doc, true);
    }
  }

  report(collectionComplete = true) {
    const docs = [...this.results.values()];
    const count = (s) => docs.filter((d) => d.status === s).length;
    return {
      discovered: docs.length, saved: count("saved"), already_present: count("already_present"),
      unavailable: count("unavailable"), failed: count("failed"),
      complete: collectionComplete && !this.issues.length && !count("failed"),
      documents: docs, issues: this.issues,
    };
  }
}
