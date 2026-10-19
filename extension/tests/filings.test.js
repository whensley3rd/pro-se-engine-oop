import test from "node:test";
import assert from "node:assert/strict";

import { FakeDir } from "./fakefs.js";
import { CaseFileIndex, Tree } from "../lib/files.js";
import { FilingBatch } from "../lib/filings.js";
import { IncompleteCollectionError, PortalError, SearchAbortedError } from "../lib/errors.js";

const pdf = (text) => Uint8Array.from(Buffer.from(`%PDF-1.4\n${text}\n%%EOF\n`, "latin1"));
const doc = (n, over = {}) => ({
  identity: `portal:${n}`, filename: `f${n}.pdf`, token: `t${n}`, url: "", unavailable: "",
  title: `2026-01-0${n} Order ${n}`, section: "#case-events", event_date: `1/0${n}/2026`, event_index: String(n),
  created: "", filed_by: "Smith", officer: "", viewer_url: "", ...over,
});
const portal = { checkStop() {} };
const info = { county: "Wake", caption: "A v B", source_url: "https://p/case" };
const FOLDER = ["Case No. 21CVS1"];

const setup = (docs, download, tail = null) => {
  const tree = new Tree(new FakeDir());
  const batch = new FilingBatch(tree, new CaseFileIndex(tree), {
    iter: async function* () { yield* docs; if (tail) throw tail; },
    download,
  });
  return { tree, batch };
};
const csvLines = async (tree) => new TextDecoder().decode(await tree.read(["Case File Index.csv"])).split("\r\n").filter(Boolean);

test("saves, de-duplicates, flags unavailable, retries a failure once, and catalogues each file", async () => {
  const attempts = {};
  const download = async (_p, d) => {
    attempts[d.identity] = (attempts[d.identity] || 0) + 1;
    if (d.identity === "portal:2" && attempts[d.identity] === 1) throw new PortalError("direct_http_202");
    return { data: pdf(d.identity), filename: d.filename, contentType: "application/pdf", expectedSize: null };
  };
  const { tree, batch } = setup([doc(1), doc(1), doc(2), doc(3, { unavailable: "restricted_by_portal" })], download);
  await batch.process(portal, "21CVS1", FOLDER, info);
  const report = batch.report();
  assert.equal(report.discovered, 3);
  assert.equal(report.saved, 2);
  assert.equal(report.unavailable, 1);
  assert.equal(report.failed, 0);
  assert.equal(report.complete, true);
  assert.equal(attempts["portal:1"], 1);
  assert.equal(attempts["portal:2"], 2); // the end-of-case retry
  const lines = await csvLines(tree);
  assert.equal(lines.length, 3); // header + two saved files
  assert.match(lines[1], /^21CVS1,Wake,A v B,Case Event,1\/01\/2026,1,Order 1,/);
  const manifest = JSON.parse(new TextDecoder().decode(await tree.read([...FOLDER, ".prose-case-files.json"])));
  assert.equal(manifest.discovery.status, "complete");
  assert.equal(manifest.documents["portal:3"].status, "unavailable");
  assert.equal(manifest.documents["portal:1"].indexed, true);
});

test("a second run finds the verified files present and downloads nothing", async () => {
  const download = async (_p, d) => ({ data: pdf(d.identity), filename: d.filename, contentType: "application/pdf" });
  const first = setup([doc(1), doc(2)], download);
  await first.batch.process(portal, "21CVS1", FOLDER, info);
  let called = 0;
  const second = new FilingBatch(first.tree, new CaseFileIndex(first.tree), {
    iter: async function* () { yield doc(1); yield doc(2); },
    download: async () => { called += 1; throw new Error("must not download"); },
  });
  await second.process(portal, "21CVS1", FOLDER, info);
  assert.equal(called, 0);
  assert.equal(second.report().already_present, 2);
  assert.equal((await csvLines(first.tree)).length, 3); // no duplicate catalogue rows
});

test("a document that keeps failing is reported failed and the case incomplete", async () => {
  const { tree, batch } = setup([doc(1)], async () => { throw new PortalError("document_download_timeout"); });
  await batch.process(portal, "21CVS1", FOLDER, info);
  const report = batch.report();
  assert.equal(report.failed, 1);
  assert.equal(report.complete, false);
  const manifest = JSON.parse(new TextDecoder().decode(await tree.read([...FOLDER, ".prose-case-files.json"])));
  assert.equal(manifest.discovery.status, "incomplete");
  assert.equal(manifest.documents["portal:1"].status, "failed");
});

test("an incomplete discovery keeps what it found and records the pagination error", async () => {
  const download = async (_p, d) => ({ data: pdf(d.identity), filename: d.filename, contentType: "application/pdf" });
  const { batch } = setup([doc(1)], download, new IncompleteCollectionError("#case-events", 2, "navigation_timeout"));
  await batch.process(portal, "21CVS1", FOLDER, info);
  assert.equal(batch.report().saved, 1);
  assert.equal(batch.paginationError.reason, "navigation_timeout");
  assert.equal(batch.report().complete, false);
});

test("stopping mid-case records 'cancelled' in the manifest and rethrows", async () => {
  const { tree, batch } = setup([doc(1)], async () => { throw new SearchAbortedError(); });
  await assert.rejects(batch.process(portal, "21CVS1", FOLDER, info), SearchAbortedError);
  const manifest = JSON.parse(new TextDecoder().decode(await tree.read([...FOLDER, ".prose-case-files.json"])));
  assert.equal(manifest.discovery.status, "cancelled");
});
