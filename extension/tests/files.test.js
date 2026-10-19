import test from "node:test";
import assert from "node:assert/strict";

import { FakeDir } from "./fakefs.js";
import { CaseFileIndex, CaseFileStore, Tree, hasDocketPdf, saveDocket } from "../lib/files.js";
import { StorageError } from "../lib/errors.js";
import { sha256Hex } from "../lib/pyjson.js";

const pdf = (text) => Uint8Array.from(Buffer.from(`%PDF-1.4\n${text}\n%%EOF\n`, "latin1"));
const doc = (over = {}) => ({
  identity: "portal:abc", filename: "Order.pdf", section: "#case-events", title: "2026-01-05 Order on motion", ...over,
});
const CASE = ["Case No. 21CVS1"];
const json = async (tree, path) => JSON.parse(new TextDecoder().decode(await tree.read(path)));

test("save writes the event-named file, the Python manifest schema and the lock sentinel", async () => {
  const tree = new Tree(new FakeDir());
  const data = pdf("one");
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    const entry = await store.save(doc(), { data, filename: "Order.pdf", contentType: "application/pdf", expectedSize: data.length });
    assert.equal(entry.saved_filename, "Case Events/2026-01-05 Case No. 21CVS1 Order on motion.pdf");
    assert.equal(entry.sha256, await sha256Hex(data));
    assert.equal(entry.indexed, false);
  });
  const manifest = await json(tree, [...CASE, ".prose-case-files.json"]);
  assert.equal(manifest.schema, "prose.case-files/1");
  assert.equal(manifest.case_number, "21CVS1");
  assert.deepEqual(Object.keys(manifest.documents), ["portal:abc"]);
  assert.equal(new TextDecoder().decode(await tree.read([...CASE, ".prose-case-files.lock"])), "PROSE_CASE_FILES_LOCK_V1\n");
});

test("hearing documents file under Hearings/Notices & Orders", async () => {
  const tree = new Tree(new FakeDir());
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    const entry = await store.save(doc({ section: "#hearings" }), { data: pdf("h"), contentType: "application/pdf" });
    assert.match(entry.saved_filename, /^Hearings\/Notices & Orders\/2026-01-05 Case No\. 21CVS1 /);
  });
});

test("a name collision with different bytes becomes v02 and nothing is overwritten", async () => {
  const tree = new Tree(new FakeDir());
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    const a = await store.save(doc({ identity: "portal:1" }), { data: pdf("a"), contentType: "application/pdf" });
    const b = await store.save(doc({ identity: "portal:2" }), { data: pdf("b"), contentType: "application/pdf" });
    assert.match(b.saved_filename, / v02\.pdf$/);
    const kept = await tree.read([...CASE, ...a.saved_filename.split("/")]);
    assert.deepEqual(kept, pdf("a"));
  });
});

test("verified returns the entry only while the file still matches size and hash", async () => {
  const tree = new Tree(new FakeDir());
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    const entry = await store.save(doc(), { data: pdf("x"), contentType: "application/pdf" });
    assert.ok(await store.verified("portal:abc"));
    await tree.overwrite([...CASE, ...entry.saved_filename.split("/")], pdf("tampered"));
    assert.equal(await store.verified("portal:abc"), null);
    assert.equal(await store.verified("portal:missing"), null);
  });
});

test("a second run reloads the manifest and rejects a foreign or changed one", async () => {
  const tree = new Tree(new FakeDir());
  await CaseFileStore.with(tree, CASE, "21CVS1", (store) => store.save(doc(), { data: pdf("x"), contentType: "application/pdf" }));
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => assert.ok(await store.verified("portal:abc")));
  await assert.rejects(CaseFileStore.with(tree, CASE, "OTHER", async () => {}), StorageError);
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    await tree.overwrite([...CASE, ".prose-case-files.json"], new TextEncoder().encode("{}"));
    await assert.rejects(store.discovery("running"), /manifest_changed_externally/);
  });
});

test("rename moves an older-named file to its event name and marks it for re-indexing", async () => {
  const tree = new Tree(new FakeDir());
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    const old = await store.save(doc({ title: "" }), { data: pdf("x"), filename: "scan.pdf", contentType: "application/pdf" });
    assert.equal(old.saved_filename, "Case Events/scan.pdf");
    const moved = await store.rename(doc(), { ...old, indexed: true });
    assert.equal(moved.saved_filename, "Case Events/2026-01-05 Case No. 21CVS1 Order on motion.pdf");
    assert.equal(moved.indexed, false);
    assert.equal(await tree.read([...CASE, "Case Events", "scan.pdf"]), null);
    assert.ok(await store.verified("portal:abc"));
    assert.equal(await store.rename(doc(), moved), moved); // already named: untouched
  });
});

test("discovery status and issues persist in the manifest", async () => {
  const tree = new Tree(new FakeDir());
  await CaseFileStore.with(tree, CASE, "21CVS1", async (store) => {
    await store.discovery("running");
    await store.discovery("incomplete", [{ case_number: "21CVS1", reason: "document_section_timeout", scope: "#case-events", page: 1 }], 2);
  });
  const manifest = await json(tree, [...CASE, ".prose-case-files.json"]);
  assert.equal(manifest.discovery.status, "incomplete");
  assert.equal(manifest.discovery.documents_observed, 2);
  assert.equal(manifest.discovery.issues[0].reason, "document_section_timeout");
});

test("dockets: skip when one exists, dedupe identical bytes, version different bytes", async () => {
  const tree = new Tree(new FakeDir());
  assert.equal(await hasDocketPdf(tree, CASE), false);
  const name = "2026-10-18 Case No. 21CVS1 Docket.pdf";
  const first = await saveDocket(tree, CASE, name, pdf("d1"));
  assert.equal(first.name, name);
  assert.equal(await hasDocketPdf(tree, CASE), true);
  assert.equal(await saveDocket(tree, CASE, name, pdf("d1")), null);
  const second = await saveDocket(tree, CASE, name, pdf("d2"));
  assert.equal(second.name, "2026-10-18 Case No. 21CVS1 Docket v02.pdf");
});

test("index CSV: BOM and header once, appended rows afterwards", async () => {
  const tree = new Tree(new FakeDir());
  const index = new CaseFileIndex(tree);
  await index.append({ CaseNumber: "21CVS1", Category: "Docket", Description: "Register of Actions", SHA256: "aa" });
  await index.append({ CaseNumber: "21CVS2", Category: "Case Event", Caption: "A, B", SHA256: "bb" });
  const bytes = await tree.read(["Case File Index.csv"]);
  assert.deepEqual([...bytes.subarray(0, 3)], [0xef, 0xbb, 0xbf]);
  const text = new TextDecoder("utf-8", { ignoreBOM: true }).decode(bytes).slice(1);
  const lines = text.split("\r\n");
  assert.equal(lines[0], "CaseNumber,County,Caption,Category,EventDate,EventIndex,Description,CreatedDateTime,JudicialOfficer,FilingParty,DownloadedDateTime,SourceUrl,LocalPath,SHA256");
  assert.equal(lines[1], "21CVS1,,,Docket,,,Register of Actions,,,,,,,aa");
  assert.equal(lines[2], '21CVS2,,"A, B",Case Event,,,,,,,,,,bb');
  assert.equal(lines.filter((l) => l.startsWith("CaseNumber")).length, 1);
});
