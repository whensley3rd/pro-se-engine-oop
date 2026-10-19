// Python's json.dumps, byte for byte, for the shapes this extension hashes or
// stores (strings, integers, booleans, null, arrays, plain objects). The
// document identity is a sha256 of this text, so the Python engine and this
// extension only recognise each other's files when the text matches exactly.
const NON_ASCII = /[\u0080-￿]/g;

function str(value, ensureAscii) {
  const text = JSON.stringify(value);
  return ensureAscii
    ? text.replace(NON_ASCII, (ch) => "\\u" + ch.charCodeAt(0).toString(16).padStart(4, "0"))
    : text;
}

export function pyJsonDumps(value, { sortKeys = false, ensureAscii = true } = {}) {
  const walk = (v) => {
    if (v === null || v === undefined) return "null";
    if (typeof v === "string") return str(v, ensureAscii);
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "number") {
      if (!Number.isInteger(v)) throw new TypeError("pyJsonDumps: only integers are supported");
      return String(v);
    }
    if (Array.isArray(v)) return "[" + v.map(walk).join(", ") + "]";
    let keys = Object.keys(v);
    if (sortKeys) keys = keys.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
    return "{" + keys.map((k) => str(k, ensureAscii) + ": " + walk(v[k])).join(", ") + "}";
  };
  return walk(value);
}

export async function sha256Hex(data) {
  const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}
