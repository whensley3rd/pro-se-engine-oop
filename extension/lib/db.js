// IndexedDB mirror of docket.py's _SCHEMA (searches, runs, cases, changes), plus a
// key/value store for the chosen output folder's directory handle. IndexedDB, not
// chrome.storage: a case's events JSON alone can outgrow chrome.storage.local's quota.
const NAME = "prose-docket";
const VERSION = 1;

function request(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export class Db {
  constructor(db) { this.db = db; }

  static open(factory = indexedDB) {
    return new Promise((resolve, reject) => {
      const req = factory.open(NAME, VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        db.createObjectStore("searches", { keyPath: "id", autoIncrement: true });
        db.createObjectStore("runs", { keyPath: "id", autoIncrement: true }).createIndex("search_id", "search_id");
        const cases = db.createObjectStore("cases", { keyPath: "id", autoIncrement: true });
        cases.createIndex("search_id", "search_id");
        cases.createIndex("search_case", ["search_id", "case_number"], { unique: true });
        db.createObjectStore("changes", { keyPath: "id", autoIncrement: true }).createIndex("run_id", "run_id");
        db.createObjectStore("kv");
      };
      req.onsuccess = () => resolve(new Db(req.result));
      req.onerror = () => reject(req.error);
    });
  }

  store(name, mode = "readonly") { return this.db.transaction(name, mode).objectStore(name); }

  get(name, key) { return request(this.store(name).get(key)); }
  all(name) { return request(this.store(name).getAll()); }
  byIndex(name, index, key) { return request(this.store(name).index(index).getAll(key)); }
  one(name, index, key) { return request(this.store(name).index(index).get(key)); }
  add(name, value) { return request(this.store(name, "readwrite").add(value)); }
  put(name, value, key) { return request(this.store(name, "readwrite").put(value, key)); }
  del(name, key) { return request(this.store(name, "readwrite").delete(key)); }

  // ---- searches ----
  searches() { return this.all("searches"); }
  search(id) { return this.get("searches", id); }

  async deleteSearch(id) {
    for (const run of await this.byIndex("runs", "search_id", id)) {
      for (const change of await this.byIndex("changes", "run_id", run.id)) await this.del("changes", change.id);
      await this.del("runs", run.id);
    }
    for (const row of await this.byIndex("cases", "search_id", id)) await this.del("cases", row.id);
    await this.del("searches", id);
  }

  // ---- runs / cases / changes ----
  runs(searchId) { return this.byIndex("runs", "search_id", searchId).then((r) => r.sort((a, b) => b.id - a.id)); }
  run(id) { return this.get("runs", id); }
  cases(searchId) {
    return this.byIndex("cases", "search_id", searchId).then((r) => r.sort((a, b) => (a.case_number < b.case_number ? -1 : 1)));
  }
  caseOf(searchId, caseNumber) { return this.one("cases", "search_case", [searchId, caseNumber]); }
  changes(runId) { return this.byIndex("changes", "run_id", runId); }

  /** Baseline rule: a search has a baseline once any run of it completed. */
  async hasCompleteRun(searchId) {
    return (await this.byIndex("runs", "search_id", searchId)).some((r) => r.status === "complete");
  }

  // ---- output folder handle ----
  saveRoot(handle) { return this.put("kv", handle, "root"); }
  loadRoot() { return this.get("kv", "root"); }
}
