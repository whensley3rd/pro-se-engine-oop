// Pure-logic tests. golden.json holds values produced by the Python engine
// (tests/gen_golden.py), so passing means both engines name, identify and
// catalogue files identically.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { pyJsonDumps } from "../lib/pyjson.js";
import {
  caseTitle, documentIdentity, eventTitle, fileName, safeStem, sanitize, versionedName, viewerUrl,
} from "../lib/names.js";
import {
  caseDetailFrom, dumpEvents, normalise, parseEvents, parseJudge, parsePortalDate, resolveStatus, validateSearch,
} from "../lib/parse.js";
import { diffCase } from "../lib/diff.js";
import { csvHeader, csvRow } from "../lib/csv.js";
import { validateDocument } from "../lib/validate.js";
import { InvalidSearchError, PortalError } from "../lib/errors.js";

const golden = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), "golden.json"), "utf8"));

test("pyJsonDumps matches Python separators, key order and ASCII escaping", () => {
  assert.equal(pyJsonDumps({ b: ["é", 1], a: null }, { sortKeys: true }), '{"a": null, "b": ["\\u00e9", 1]}');
  assert.equal(pyJsonDumps({ a: "é" }, { ensureAscii: false }), '{"a": "é"}');
  assert.throws(() => pyJsonDumps(1.5), TypeError);
});

test("document identity equals the Python engine's", async () => {
  for (const { item, id } of golden.identity) assert.equal(await documentIdentity(item), id, JSON.stringify(item));
});

test("dumpEvents and normalise equal the Python engine's", () => {
  const { detail, result } = golden.normalise;
  assert.equal(dumpEvents(detail.events), result.events_json);
  assert.deepEqual(normalise(detail), result);
});

test("event titles, case titles, stems and file names equal the Python engine's", () => {
  for (const { args, result } of golden.event_title) assert.equal(eventTitle(...args), result, args.join("|"));
  for (const { args, result } of golden.case_title) assert.equal(caseTitle(...args), result);
  for (const { arg, result } of golden.safe_stem) assert.equal(safeStem(arg), result, arg);
  for (const { args, result } of golden.filename) assert.equal(fileName(...args), result, args.join("|"));
  for (const { arg, result } of golden.sanitize) assert.equal(sanitize(arg), result);
});

test("viewer URL encoding equals the Python engine's", () => {
  const { base, case: number, parts, result } = golden.viewer_url;
  assert.equal(viewerUrl(base, number, parts), result);
});

test("CSV header and rows equal Python csv output (BOM added by the writer)", () => {
  assert.equal(csvHeader() + csvRow(golden.csv.row), golden.csv.text);
});

test("dates and statuses equal the Python engine's", () => {
  for (const { arg, result } of golden.parse_date) assert.equal(parsePortalDate(arg), result, arg);
  for (const { arg, result } of golden.status) assert.equal(resolveStatus(arg), result, arg);
});

test("versionedName appends v02, v03 on collisions", async () => {
  const taken = new Set(["a.pdf", "a v02.pdf"]);
  assert.equal(await versionedName("a.pdf", async (n) => taken.has(n)), "a v03.pdf");
  assert.equal(await versionedName("b.pdf", async (n) => taken.has(n)), "b.pdf");
});

test("parseEvents reads the portal's event blocks and drops the duplicate render", () => {
  const block = [
    "01/05/2026", "Order on motion (Judicial Officer: JONES, A)", "Filed By: Smith, J", "Judicial Officer: JONES, A",
    "▸", "Created: 01/06/2026 9:15 AM", "Index # 12",
  ].join("\n");
  const events = parseEvents([block, block, "", "02/01/2026\nNotice\nIndex # 13"]);
  assert.equal(events.length, 2);
  assert.deepEqual(events[0], {
    index: "12", event_date: "2026-01-05", description: "Order on motion (Judicial Officer: JONES, A)",
    filing_party: "Smith, J", judicial_officer: "JONES, A", created_text: "01/06/2026 9:15 AM",
  });
  assert.equal(events[1].description, "Notice");
  assert.equal(parseJudge("Hearings\nJudicial Officer: DOE, JANE\nx"), "DOE, JANE");
});

test("caseDetailFrom prefers case-page labels and falls back to the result row", () => {
  const row = { case_number: "21CVS1", style: "A v B", case_type: "Civil", status: "Pending", filed_date: "1/1/2026", location: "Wake" };
  const detail = caseDetailFrom(row, { "Case\xa0Status:": "03/31/2026 · Closed" }, "J", []);
  assert.equal(detail.status, "03/31/2026 · Closed");
  assert.equal(detail.case_type, "Civil");
  assert.equal(normalise(detail).status, "Closed");
});

test("diffCase covers all eight change types and the baseline rule", () => {
  const base = { style: "S", case_type: "T", status: "Open", filed_date: "2026-01-01", location: "L", judge: "J", events_json: "[]" };
  assert.deepEqual(diffCase(null, base, "21CVS1", true), []);
  assert.deepEqual(diffCase(base, { ...base, status: "x" }, "21CVS1", true), []);
  assert.deepEqual(diffCase(null, base, "21CVS1", false), [{ change_type: "new_case", old_value: "", new_value: "21CVS1" }]);
  const next = { style: "S2", case_type: "T2", status: "Closed", filed_date: "2026-02-02", location: "L2", judge: "J2", events_json: "[1]" };
  const kinds = diffCase(base, next, "21CVS1", false).map((c) => c.change_type);
  assert.deepEqual(kinds, ["style", "case_type", "status", "filed_date", "location", "judge", "events"]);
  assert.deepEqual(diffCase(base, base, "21CVS1", false), []);
});

test("validateSearch rejects the same fields the Python engine does", () => {
  const field = (label, params) => {
    try { validateSearch(label, params); } catch (e) { assert.ok(e instanceof InvalidSearchError); return e.field; }
    return "";
  };
  assert.equal(field("", { mode: "attorney" }), "label");
  assert.equal(field("x", { mode: "attorney" }), "bar_number");
  assert.equal(field("x", { mode: "party", last_name: "Doe" }), "first_name");
  assert.equal(field("x", { mode: "date_range" }), "filing_dates");
  assert.equal(field("x", { mode: "attorney", bar_number: "1", start_date: "2026-02-01", end_date: "2026-01-01" }), "filing_date_order");
  assert.equal(field("x", { mode: "attorney", bar_number: "1", dob_from: "2000-01-01" }), "dob_mode");
  assert.equal(field("x", { mode: "case_number", case_number: "1", status: "bogus" }), "status");
  assert.equal(field("x", { mode: "case_number", case_number: "1", status: "pending" }), "");
});

const bytes = (text) => Uint8Array.from(Buffer.from(text, "latin1"));
test("validateDocument accepts complete PDFs and rejects HTML, truncation and error bodies", () => {
  const pdf = bytes("%PDF-1.4\n...\n%%EOF\n");
  validateDocument({ data: pdf, contentType: "application/pdf", filename: "a.pdf" });
  const code = (payload) => { try { validateDocument(payload); } catch (e) { assert.ok(e instanceof PortalError); return e.message; } return ""; };
  assert.equal(code({ data: bytes("%PDF-1.4 cut off"), contentType: "application/pdf" }), "document_pdf_incomplete");
  assert.equal(code({ data: bytes("<!DOCTYPE html><html>"), contentType: "application/pdf" }), "document_response_html");
  assert.equal(code({ data: bytes("hello"), contentType: "application/pdf", filename: "a.pdf" }), "document_pdf_signature");
  assert.equal(code({ data: bytes('{"error":"x"}'), contentType: "application/json" }), "document_response_error");
  assert.equal(code({ data: pdf, expectedSize: 3 }), "document_response_incomplete");
  assert.equal(code({ data: new Uint8Array(0) }), "document_response_incomplete");
});

import { describeChange } from "../lib/diff.js";
test("describeChange summarises field changes and new events", () => {
  assert.equal(describeChange({ change_type: "status", old_value: "Open", new_value: "Closed" }), "status: Open → Closed");
  assert.equal(describeChange({ change_type: "new_case", old_value: "", new_value: "21CVS1" }), "New case");
  const before = JSON.stringify([{ index: "1", event_date: "2026-01-01", description: "Complaint" }]);
  const after = JSON.stringify([{ index: "1", event_date: "2026-01-01", description: "Complaint" }, { index: "2", event_date: "2026-02-02", description: "Answer" }]);
  assert.equal(describeChange({ change_type: "events", old_value: before, new_value: after }), "1 new event(s): 2026-02-02 Answer");
});
