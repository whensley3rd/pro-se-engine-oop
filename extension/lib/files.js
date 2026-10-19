// The case tree on disk, through a File System Access directory handle. Ported
// from _CaseFileStore / _CaseFileIndex / _save_versioned so the Python engine and
// this extension read each other's folders: same layout, same manifest schema
// ("prose.case-files/1"), same names, same Case File Index.csv. Nothing is ever
// overwritten except the app-owned manifest.
//
// Not ported: the OS-level file lock. A Web Lock keeps two extension tabs apart;
// it cannot keep the Python app out. Do not run both engines on one folder at once.
import { StorageError } from "./errors.js";
import { csvHeader, csvRow } from "./csv.js";
import {
  CASE_FILE_INDEX, DOCKET_PDF_PATTERN, caseTitle, fileName, pathSuffix, subdirFor, versionedName,
} from "./names.js";
import { sha256Hex } from "./pyjson.js";
import { validateDocument } from "./validate.js";

const SCHEMA = "prose.case-files/1";
const LOCK_NAME = ".prose-case-files.lock";
const LOCK_TEXT = "PROSE_CASE_FILES_LOCK_V1\n";
const MANIFEST = ".prose-case-files.json";

const enc = new TextEncoder();
const dec = new TextDecoder();
const nowIso = () => new Date().toISOString();
const isMissing = (e) => e && (e.name === "NotFoundError" || e.name === "TypeMismatchError");
const wrap = (prefix, error) => (error instanceof StorageError ? error : new StorageError(`${prefix}:${error?.name || ""}:${error?.message || error}`));

/** A directory handle with path-array helpers. `root` is a FileSystemDirectoryHandle. */
export class Tree {
  constructor(root) { this.root = root; }

  async dir(parts, create = false) {
    let handle = this.root;
    for (const part of parts) handle = await handle.getDirectoryHandle(part, { create });
    return handle;
  }

  async dirOrNull(parts) {
    try { return await this.dir(parts, false); } catch (e) { if (isMissing(e)) return null; throw e; }
  }

  async fileHandle(parts, create = false) {
    const dir = await this.dir(parts.slice(0, -1), create);
    return dir.getFileHandle(parts[parts.length - 1], { create });
  }

  async exists(parts) {
    try { await this.fileHandle(parts); return true; } catch (e) { if (isMissing(e)) return false; throw e; }
  }

  async read(parts) {
    try {
      const file = await (await this.fileHandle(parts)).getFile();
      return new Uint8Array(await file.arrayBuffer());
    } catch (e) { if (isMissing(e)) return null; throw e; }
  }

  async writeNew(parts, bytes) {
    if (await this.exists(parts)) throw new StorageError(`exists:${parts.join("/")}`);
    await this.overwrite(parts, bytes);
  }

  async overwrite(parts, bytes) {
    const handle = await this.fileHandle(parts, true);
    const writable = await handle.createWritable(); // written to a swap file, committed on close
    try { await writable.write(bytes); } finally { await writable.close(); }
  }

  async remove(parts) {
    const dir = await this.dir(parts.slice(0, -1));
    await dir.removeEntry(parts[parts.length - 1]);
  }

  async names(parts) {
    const dir = await this.dirOrNull(parts);
    if (!dir) return [];
    const out = [];
    for await (const [name, handle] of dir.entries()) if (handle.kind === "file") out.push(name);
    return out;
  }
}

/** Relative '/'-separated path at most three deep with no '..' — or null (not ours). */
function insidePath(name) {
  if (!name || name.includes("\\") || name.startsWith("/")) return null;
  const parts = name.split("/");
  if (parts.length > 3 || parts.some((p) => p === "" || p === "." || p === "..")) return null;
  return parts;
}

export class CaseFileStore {
  constructor(tree, folder, caseNumber) {
    this.tree = tree;
    this.folder = folder; // path parts of the case folder under the chosen root
    this.caseNumber = caseNumber;
    this.manifest = null;
    this.previous = "";
  }

  /** Runs fn(store) holding the case's lock; one writer per case across extension tabs. */
  static async with(tree, folder, caseNumber, fn) {
    const run = async () => {
      const store = new CaseFileStore(tree, folder, caseNumber);
      await store.load();
      return fn(store);
    };
    if (typeof navigator !== "undefined" && navigator.locks) {
      return navigator.locks.request(`prose-case-files:${caseNumber}`, { ifAvailable: true }, async (lock) => {
        if (!lock) throw new StorageError("case_files_locked");
        return run();
      });
    }
    return run();
  }

  async load() {
    try {
      await this.tree.dir(this.folder, true);
      const lock = await this.tree.read([...this.folder, LOCK_NAME]);
      if (lock === null) await this.tree.overwrite([...this.folder, LOCK_NAME], enc.encode(LOCK_TEXT));
      else if (dec.decode(lock) !== LOCK_TEXT) throw new StorageError("foreign_manifest_lock");
      const bytes = await this.tree.read([...this.folder, MANIFEST]);
      if (bytes === null) {
        this.manifest = { schema: SCHEMA, case_number: this.caseNumber, documents: {} };
        this.previous = "";
      } else {
        this.previous = dec.decode(bytes);
        const m = JSON.parse(this.previous);
        if (!m || typeof m !== "object" || m.schema !== SCHEMA || m.case_number !== this.caseNumber ||
          !m.documents || typeof m.documents !== "object" || Array.isArray(m.documents)) {
          throw new StorageError("foreign_or_invalid_manifest");
        }
        this.manifest = m;
      }
    } catch (error) {
      throw new StorageError(`case_file_manifest:${error?.message || error}`);
    }
  }

  async verified(identity) {
    const entry = this.manifest.documents[identity];
    if (!entry || typeof entry !== "object" || entry.status !== "saved") return null;
    const parts = insidePath(entry.saved_filename || "");
    if (!parts) return null;
    try {
      const data = await this.tree.read([...this.folder, ...parts]);
      if (!data || data.length !== entry.size || await sha256Hex(data) !== entry.sha256) return null;
      validateDocument({ data, filename: entry.original_filename, contentType: entry.content_type || "application/octet-stream" });
    } catch { return null; }
    return entry;
  }

  /** Moves a verified file saved under an older name to its event name. */
  async rename(doc, entry) {
    const title = caseTitle(doc.title, this.caseNumber);
    if (!title) return entry;
    const subdir = subdirFor(doc.section);
    const wanted = fileName(entry.original_filename, title, entry.content_type || "application/octet-stream");
    const suffix = pathSuffix(wanted);
    const stem = suffix ? wanted.slice(0, -suffix.length) : wanted;
    const escape = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (new RegExp(`^${escape(`${subdir}/${stem}`)}(?: v\\d{2,})?${escape(suffix)}$`).test(entry.saved_filename)) return entry;
    try {
      const from = [...this.folder, ...entry.saved_filename.split("/")];
      const data = await this.tree.read(from);
      if (!data) return entry;
      const folder = [...this.folder, ...subdir.split("/")];
      await this.tree.dir(folder, true);
      const name = await versionedName(wanted, (n) => this.tree.exists([...folder, n]));
      await this.tree.writeNew([...folder, name], data);
      await this.tree.remove(from);
      const moved = { ...entry, saved_filename: `${subdir}/${name}`, indexed: false };
      await this.record(doc.identity, moved);
      return moved;
    } catch (error) { throw wrap("document_rename", error); }
  }

  async record(identity, entry) {
    this.manifest.documents[identity] = entry;
    await this.flush();
  }

  async discovery(status, issues = [], observed = 0) {
    const now = nowIso();
    const previous = this.manifest.discovery || {};
    this.manifest.discovery = {
      status, started_at: status === "running" ? now : previous.started_at || now,
      finished_at: status === "running" ? null : now, documents_observed: observed,
      issues: issues.map((i) => ({ case_number: i.case_number, reason: i.reason, scope: i.scope || "", page: i.page || 1, diagnostics: i.diagnostics || null })),
    };
    await this.flush();
  }

  async flush() {
    const path = [...this.folder, MANIFEST];
    try {
      const current = await this.tree.read(path);
      if ((current ? dec.decode(current) : "") !== this.previous) throw new StorageError("manifest_changed_externally");
      const text = JSON.stringify(this.manifest, null, 2);
      await this.tree.overwrite(path, enc.encode(text));
      this.previous = text;
    } catch (error) { throw wrap("manifest_write", error); }
  }

  /** Validates and saves a payload without overwriting; a taken name gets " v02", " v03"... */
  async save(doc, payload) {
    validateDocument(payload);
    const original = payload.filename || doc.filename;
    const name0 = fileName(original, caseTitle(doc.title, this.caseNumber), payload.contentType);
    const subdir = subdirFor(doc.section);
    const folder = [...this.folder, ...subdir.split("/")];
    try {
      await this.tree.dir(folder, true);
      const name = await versionedName(name0, (n) => this.tree.exists([...folder, n]));
      await this.tree.writeNew([...folder, name], payload.data);
      const entry = {
        status: "saved", original_filename: original, saved_filename: `${subdir}/${name}`,
        size: payload.data.length, sha256: await sha256Hex(payload.data),
        content_type: payload.contentType, indexed: false,
      };
      await this.record(doc.identity, entry);
      return entry;
    } catch (error) { throw wrap("document_save", error); }
  }
}

// ---- docket PDFs ---------------------------------------------------------------------

/** Whether the case's Docket folder already holds a printed docket (no PDF is ever re-printed). */
export async function hasDocketPdf(tree, caseFolder) {
  try { return (await tree.names([...caseFolder, "Docket"])).some((n) => DOCKET_PDF_PATTERN.test(n)); } catch (e) { throw wrap("docket_folder", e); }
}

/** Saves a docket PDF unless an identical one is there; returns {name, sha256} or null. */
export async function saveDocket(tree, caseFolder, name, data) {
  const folder = [...caseFolder, "Docket"];
  try {
    const digest = await sha256Hex(data);
    await tree.dir(folder, true);
    for (const existing of await tree.names(folder)) {
      if (!DOCKET_PDF_PATTERN.test(existing)) continue;
      const bytes = await tree.read([...folder, existing]);
      if (bytes && await sha256Hex(bytes) === digest) return null;
    }
    const unique = await versionedName(name, (n) => tree.exists([...folder, n]));
    await tree.writeNew([...folder, unique], data);
    return { name: unique, sha256: digest, path: [...folder, unique] };
  } catch (error) { throw wrap("docket_save", error); }
}

// ---- Case File Index.csv ----------------------------------------------------------------

export class CaseFileIndex {
  constructor(tree) { this.tree = tree; this.queue = Promise.resolve(); }

  /** Appends are queued: several portal windows write to this one file. */
  append(row) {
    const run = this.queue.then(() => this.write(row));
    this.queue = run.catch(() => {});
    return run;
  }

  async write(row) {
    try {
      const path = [CASE_FILE_INDEX];
      const handle = await this.tree.fileHandle(path, true);
      const size = (await handle.getFile()).size;
      // The BOM goes at the start of a new file only; later appends never repeat it.
      const text = (size === 0 ? "﻿" + csvHeader() : "") + csvRow(row);
      const writable = await handle.createWritable({ keepExistingData: true });
      try { await writable.seek(size); await writable.write(enc.encode(text)); } finally { await writable.close(); }
    } catch (error) { throw wrap("case_file_index", error); }
  }
}
