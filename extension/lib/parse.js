// Parsing and normalisation, ported from src/features/docket.py. Everything
// here is a pure function of text; the DOM reads live in portal-dom.js.
import { pyJsonDumps } from "./pyjson.js";
import { InvalidSearchError } from "./errors.js";

export const PORTAL_HOST = "https://portal-nc.tylertech.cloud";
export const PORTAL_BASE = `${PORTAL_HOST}/Portal`;
export const SEARCH_URL = `${PORTAL_BASE}/Home/Dashboard/29`;

// caseCriteria_CaseStatus combobox, (Text, Value) — copied from docket.py.
export const CASE_STATUSES = [
  ["Active Reopened", "AR"], ["Adjudicated Incompetent", "AINC"], ["Administrative Closure", "ADMC"],
  ["ADR - Alternative Dispute Resolution", "ADR"], ["Appealed", "APL"], ["Appealed - Appellate", "APTAP"],
  ["Archived", "ARCV"], ["Closed", "CLO"], ["Competency Restored", "CR"], ["Complete", "CMP"],
  ["Completed", "COMP"], ["Consolidated", "CNSLD"], ["Disposed", "DIS"],
  ["Disposed - Clerk of Superior Court", "DCLER"], ["Disposed - Discontinued", "DDISC"],
  ["Disposed - Dismissal on Order of the Court", "DCTDS"], ["Disposed - Final Judgment No Trial", "DFJNT"],
  ["Disposed - Other", "DOTHR"], ["Disposed - Post Disposition Activity", "DPOST"],
  ["Disposed - Trial by Judge", "DTRJU"], ["Disposed - Trial by Jury", "DTRJR"],
  ["Disposed - Trial by Magistrate", "DTRMG"], ["Disposed - Voluntary Dismissal", "DVOLD"],
  ["Filed", "FIL"], ["Inactive", "INA"], ["Incompetent to Stand Trial (Incapable to Proceed)", "IST"],
  ["Inpatient Involuntarily Committed", "IIC"], ["IVC: No Longer Meets Criteria", "IVCNLMC"],
  ["IVC: Signed Voluntary", "IVCSV"], ["Match", "MATCH"], ["No Match", "NM"], ["Not Complete", "NC"],
  ["Not Guilty by Reason of Insanity", "NGRI"], ["Outpatient Commitment Dangerous", "OCD"],
  ["Pending", "PEND"], ["Pending - Reported to DMV", "PRTDMV"], ["Pending Expungement", "PE"],
  ["Received", "RCV"], ["Rejected", "RJCT"], ["Remanded", "REM"], ["Removal of Mental Health Bar", "RMHB"],
  ["Reopened", "REOP"], ["Return to SBI", "RTSBI"], ["Small Claims Appeal", "SCA"],
  ["SPC Index Conversion", "SIC"], ["Stayed", "STAY"], ["Substance Abuse Commitment", "SAC"],
  ["Transfer of SPC File", "TSPC"], ["Transfer to Another County", "TTAC"],
  ["Transferred to Superior Court", "TTSC"], ["Transferred to Superior Court - Juvenile", "TTSCJ"],
  ["Transferred to US District Court", "TTUSDC"], ["Trial De Novo", "ATDN"], ["Unserved", "US"],
  ["Verified", "VRF"], ["Voluntarily Dismissed with Leave", "VL"],
  ["Will/Codicil for Safekeeping Withdrawn", "WCSW"],
];

export const SEARCH_MODES = ["attorney", "case_number", "party", "date_range"];
export const SEARCH_BY = {
  attorney: "AttorneyBarNumber", case_number: "CaseNumber", party: "PartyName", date_range: "SmartSearch",
};

/** Portal code for a status label or code; null when unknown, "" for empty. */
export function resolveStatus(text) {
  if (!text || !text.trim()) return "";
  const needle = text.trim().toLowerCase();
  const hit = CASE_STATUSES.find(([label, code]) => needle === label.toLowerCase() || needle === code.toLowerCase());
  return hit ? hit[1] : null;
}

const isRealDate = (y, m, d) => {
  const t = new Date(Date.UTC(y, m - 1, d));
  return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
};

/** "MM/DD/YYYY" (portal) or ISO "YYYY-MM-DD" to an ISO date string; anything else is null. */
export function parsePortalDate(text) {
  text = (text || "").trim();
  if (!text) return null;
  const m = /^\s*(\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(text);
  const pad = (n, w) => String(n).padStart(w, "0");
  if (m) {
    const [mo, d, y] = [Number(m[1]), Number(m[2]), Number(m[3])];
    return isRealDate(y, mo, d) ? `${pad(y, 4)}-${pad(mo, 2)}-${pad(d, 2)}` : null;
  }
  const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(text);
  if (iso && isRealDate(Number(iso[1]), Number(iso[2]), Number(iso[3]))) return iso[0];
  return null;
}

/** Throws InvalidSearchError(field) exactly where _validate_search does. */
export function validateSearch(label, params) {
  if (!label || !label.trim()) throw new InvalidSearchError("label");
  const mode = params.mode;
  if (!SEARCH_MODES.includes(mode)) throw new InvalidSearchError("mode");
  if (mode === "attorney" && !(params.bar_number || "").trim()) throw new InvalidSearchError("bar_number");
  if (mode === "case_number" && !(params.case_number || "").trim()) throw new InvalidSearchError("case_number");
  if (mode === "party" && !(params.last_name || "").trim()) throw new InvalidSearchError("last_name");
  if (mode === "party" && !(params.first_name || "").trim()) throw new InvalidSearchError("first_name");
  if (mode === "date_range" && !params.start_date && !params.end_date) throw new InvalidSearchError("filing_dates");
  if (params.start_date && params.end_date && params.start_date > params.end_date) {
    throw new InvalidSearchError("filing_date_order");
  }
  if (params.dob_from && params.dob_to && params.dob_from > params.dob_to) throw new InvalidSearchError("dob_order");
  if ((params.dob_from || params.dob_to) && !["party", "case_number"].includes(mode)) {
    throw new InvalidSearchError("dob_mode");
  }
  if (resolveStatus(params.status || "") === null) throw new InvalidSearchError("status");
}

// ---- Register of Actions text ------------------------------------------------

const JUDGE_RE = /Judicial Officer:\s*([A-Z][A-Z ,.]+)/;
const EVENT_INDEX_RE = /Index\s*#\s*(\d+)/;
const EVENT_DATE_LINE_RE = /^\d{1,2}\/\d{1,2}\/\d{4}$/;
const EVENT_CREATED_RE = /Created[:\s]+(\d{1,2}\/\d{1,2}\/\d{4}\s+\d{1,2}:\d{2}\s*(?:AM|PM))/i;
const EVENT_FILED_BY_RE = /^Filed\s+By:\s*(.*)$/i;
const EVENT_OFFICER_RE = /^Judicial Officer:\s*(.*)$/i;
const EVENT_META_LINE_RES = [/^Created[:\s]/i, /^Index\s*#/i];
const LINE_BREAKS = new RegExp("\r\n|[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]");

export function parseJudge(hearingsText) {
  const m = JUDGE_RE.exec(hearingsText || "");
  return m ? m[1].trim() : "";
}

/**
 * Case Events from `.roa-event-info-event` innerText blocks. The portal draws
 * each event twice, so blocks are de-duplicated on "Index #".
 */
export function parseEvents(texts) {
  const events = [];
  const seen = new Set();
  for (const text of texts || []) {
    if (!text) continue;
    let index = "";
    const m = EVENT_INDEX_RE.exec(text);
    if (m) {
      index = m[1];
      if (seen.has(index)) continue;
      seen.add(index);
    }
    const lines = text.split(LINE_BREAKS).map((l) => l.trim()).filter(Boolean);
    let eventDate = null;
    if (lines.length && EVENT_DATE_LINE_RE.test(lines[0])) eventDate = parsePortalDate(lines.shift());
    const created = EVENT_CREATED_RE.exec(text);
    let filedBy = "", officer = "";
    const description = [];
    for (const line of lines) {
      const fm = EVENT_FILED_BY_RE.exec(line);
      const om = EVENT_OFFICER_RE.exec(line);
      if (fm) filedBy = filedBy || fm[1].trim();
      else if (om) officer = officer || om[1].trim();
      else if (EVENT_META_LINE_RES.some((re) => re.test(line))) continue;
      else if (Array.from(line).length > 1 || /^[\p{L}\p{N}]$/u.test(line)) description.push(line); // drop lone icon glyphs
    }
    events.push({
      index, event_date: eventDate || "", description: description.join(" | "),
      filing_party: filedBy, judicial_officer: officer, created_text: created ? created[1].trim() : "",
    });
  }
  return events;
}

/** Canonical events JSON — sort_keys, ensure_ascii=False, as _dump_events. */
export function dumpEvents(events) {
  return pyJsonDumps(events.map((e) => ({
    index: e.index, event_date: e.event_date || "", description: e.description,
    filing_party: e.filing_party, judicial_officer: e.judicial_officer, created_text: e.created_text,
  })), { sortKeys: true, ensureAscii: false });
}

const STATUS_DATE_PREFIX = /^\d{2}\/\d{2}\/\d{4}\s*[·\xa0\s]+/;

/** Storage form of a portal snapshot (_normalise). */
export function normalise(detail) {
  const filed = parsePortalDate(detail.filed_date);
  return {
    style: (detail.style || "").trim(),
    case_type: (detail.case_type || "").trim(),
    status: (detail.status || "").replace(STATUS_DATE_PREFIX, "").trim(),
    filed_date: filed || "",
    location: (detail.location || "").trim(),
    judge: (detail.judge || "").trim(),
    events_json: dumpEvents(detail.events || []),
  };
}

/** Case header fields from the `.roa-label` / `.roa-value` pairs, with the result-row values as fallback. */
export function caseDetailFrom(row, labelValues, judge, events) {
  const lv = labelValues || {};
  const pick = (...keys) => keys.map((k) => lv[k]).find(Boolean);
  return {
    case_number: row.case_number,
    style: row.style,
    case_type: pick("Case\xa0Type:", "Case Type:") || row.case_type,
    status: pick("Case\xa0Status:", "Case Status:") || row.status,
    filed_date: pick("Filed on:", "Filed on") || row.filed_date,
    location: pick("Location:", "Location") || row.location,
    judge, events,
  };
}
