// File and document naming, ported from src/features/_docket_files.py and
// _docket_documents.py so both engines name, identify and catalogue files alike.
import { pyJsonDumps, sha256Hex } from "./pyjson.js";

export const CASE_FILE_INDEX = "Case File Index.csv";
export const EVENTS_DIR = "Case Events";
export const HEARINGS_DIR = "Hearings/Notices & Orders";
export const DOCKET_PDF_PATTERN = /^.* Case No\. .* Docket.*\.pdf$/i; // _DOCKET_PDF_GLOB

const WIN_ILLEGAL = /[<>:"/\\|?*\x00-\x1f]/g;

// Python's Path(name).suffix
export function pathSuffix(name) {
  const dot = name.lastIndexOf(".");
  return dot <= 0 || dot === name.length - 1 ? "" : name.slice(dot);
}

const MIME_EXT = {
  "application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
  "image/tiff": ".tiff", "text/plain": ".txt", "application/zip": ".zip", "application/msword": ".doc",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
  "application/octet-stream": ".bin",
};

const cut = (text, n) => Array.from(text).slice(0, n).join("");

export function sanitize(text) {
  return text.replace(WIN_ILLEGAL, " ").replace(/\s+/g, " ").trim();
}

export function eventTitle(date, kind, description) {
  const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(date.trim());
  kind = kind.trim().split(/\s+/).filter(Boolean).join(" ");
  description = description.trim().split(/\s+/).filter(Boolean).join(" ");
  if (!m || !kind) return "";
  const label = description.toLowerCase().startsWith(kind.toLowerCase())
    ? description
    : description ? `${kind} - ${description}` : kind;
  return `${m[3]}-${String(Number(m[1])).padStart(2, "0")}-${String(Number(m[2])).padStart(2, "0")} ${label}`;
}

export function caseTitle(title, caseNumber) {
  if (!title) return "";
  return `${cut(title, 10)} Case No. ${caseNumber} ${Array.from(title).slice(11).join("")}`;
}

export function safeStem(stem) {
  stem = cut(stem.replace(WIN_ILLEGAL, "_"), 150).replace(/^[ .]+|[ .]+$/g, "");
  if (/^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i.test(stem)) stem = "_" + stem;
  return stem;
}

export function fileName(original, title, contentType) {
  let name = original.replace(/\\/g, "/").split("/").pop();
  name = name.replace(WIN_ILLEGAL, "_").replace(/^[ .]+|[ .]+$/g, "") || "Document";
  const full = pathSuffix(name);
  let suffix = full.slice(0, 16);
  if (!suffix) suffix = MIME_EXT[contentType.split(";")[0].trim().toLowerCase()] || ".bin";
  const stem = full ? name.slice(0, -full.length) : name;
  return `${safeStem(title) || safeStem(stem) || "Document"}${suffix}`;
}

// "name vNN.ext" when `name` is taken (_publish); `taken` answers "does it exist?".
export async function versionedName(name, taken) {
  const suffix = pathSuffix(name);
  const stem = suffix ? name.slice(0, -suffix.length) : name;
  let candidate = name;
  for (let version = 2; await taken(candidate); version += 1) {
    candidate = `${stem} v${String(version).padStart(2, "0")}${suffix}`;
  }
  return candidate;
}

export function subdirFor(section) {
  return section === "#hearings" ? HEARINGS_DIR : EVENTS_DIR;
}

// encodeURIComponent leaves exactly the characters Python's quote(safe="!'()*")
// does, so the portal's own address builder and this one agree.
export function viewerUrl(base, caseNumber, parts) {
  if (!parts || !parts.document_id || !caseNumber) return "";
  const query = [
    ["documentID", parts.document_id], ["caseNum", caseNumber],
    ["locationId", parts.node_id ?? ""], ["caseId", parts.case_id ?? ""],
    ["docTypeId", parts.doc_type_id ?? ""], ["isVersionId", parts.is_version_id ? "true" : "false"],
  ];
  for (const [key, field] of [["docType", "doc_type"], ["docName", "doc_name"], ["eventName", "event_name"]]) {
    if (parts[field]) query.push([key, parts[field]]);
  }
  return base.replace(/\/+$/, "") + "/DocumentViewer/DisplayDoc?" +
    query.map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
}

// Stable identity of a portal document: the sha256 of its id fields, as the
// Python engine computes it (_docket_documents._identity).
export async function documentIdentity(item) {
  const canonical = async (fields) => {
    const groups = {};
    for (const [key, value] of Object.entries(fields)) {
      const lower = key.toLowerCase();
      const kind = [["attachment", "attach"], ["document", "doc"], ["file", "file"], ["event", "event"]]
        .find(([, needle]) => lower.includes(needle));
      (groups[kind ? kind[0] : "other"] ||= new Set()).add(String(value));
    }
    const wanted = groups.attachment ? ["document", "attachment"]
      : groups.document ? ["document"] : groups.file ? ["file"] : Object.keys(groups);
    const stable = {};
    for (const k of wanted) if (groups[k]) stable[k] = [...groups[k]].sort();
    return "portal:" + await sha256Hex(pyJsonDumps(stable, { sortKeys: true }));
  };

  if (item.identity && Object.keys(item.identity).length) return canonical(item.identity);
  const href = item.href || "";
  if (href) {
    let url = null;
    try { url = new URL(href); } catch { /* not an absolute address */ }
    if (url) {
      const pairs = {};
      for (const [k, v] of url.searchParams) {
        const key = k.toLowerCase();
        if (["documentid", "documentkey", "attachmentid", "fileid"].some((s) => key.includes(s))) pairs[key] = v;
      }
      if (Object.keys(pairs).length) return canonical(pairs);
      if (url.pathname.toLowerCase().includes("/document/")) {
        const tail = decodeURIComponent(url.pathname.replace(/\/+$/, "").split("/").pop());
        if (/^(?:\d+|[0-9a-fA-F-]{32,36})$/.test(tail)) return canonical({ documentid: tail });
      }
    }
  }
  if (item.event_index && item.event_document_count === 1) {
    const value = [item.section === "#hearings" ? "hearing" : "event", item.event_index];
    return "event-index:" + await sha256Hex(pyJsonDumps(value));
  }
  return "";
}
