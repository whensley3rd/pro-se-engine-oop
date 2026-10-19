// Document integrity checks, ported from _docket_files._validate_document.
// Not ported: PyMuPDF's page-count check on PDFs and the zip CRC test; a PDF is
// accepted on its %PDF- header and %%EOF trailer, a zip on its PK header.
import { PortalError } from "./errors.js";

const latin1 = (bytes) => {
  let out = "";
  for (let i = 0; i < bytes.length; i += 1) out += String.fromCharCode(bytes[i]);
  return out;
};

/** payload: {data: Uint8Array, filename, contentType, expectedSize}. Throws PortalError(code). */
export function validateDocument(payload) {
  const { data } = payload;
  const contentType = (payload.contentType || "").toLowerCase();
  const filename = (payload.filename || "").toLowerCase();
  if (!data || !data.length || (payload.expectedSize != null && data.length !== payload.expectedSize)) {
    throw new PortalError("document_response_incomplete");
  }
  let start = 0;
  const head8k = data.subarray(0, 8192);
  while (start < head8k.length && [0xef, 0xbb, 0xbf, 0x00, 0x20, 0x09, 0x0d, 0x0a].includes(head8k[start])) start += 1;
  const head = latin1(head8k.subarray(start)).toLowerCase();
  if (contentType.includes("html") || /<(?:!doctype\s+html|html|head|body|script|form)\b/.test(head)) {
    throw new PortalError("document_response_html");
  }
  const isPdf = latin1(data.subarray(0, 5)) === "%PDF-";
  if (isPdf) {
    if (!latin1(data.subarray(Math.max(0, data.length - 2048))).includes("%%EOF")) {
      throw new PortalError("document_pdf_incomplete");
    }
  } else if (contentType.includes("pdf") || filename.endsWith(".pdf")) {
    throw new PortalError("document_pdf_signature");
  } else if (data[0] === 0x50 && data[1] === 0x4b && data[2] === 0x03 && data[3] === 0x04) {
    // zip container: header only (no CRC walk in the extension)
  } else if (/^\{"(?:error|message|status)/.test(head)) {
    throw new PortalError("document_response_error");
  } else if (/^(?:access denied|unauthorized|forbidden|internal server error)/.test(head)) {
    throw new PortalError("document_response_error");
  }
}
