// An in-memory stand-in for the File System Access API, just enough for lib/files.js.
class NotFound extends Error { constructor(m) { super(m); this.name = "NotFoundError"; } }

export class FakeFile {
  constructor() { this.bytes = new Uint8Array(0); this.kind = "file"; }
  async getFile() {
    const bytes = this.bytes;
    return { size: bytes.length, arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length) };
  }
  async createWritable({ keepExistingData = false } = {}) {
    const file = this;
    let buffer = keepExistingData ? Uint8Array.from(file.bytes) : new Uint8Array(0);
    let position = buffer.length;
    return {
      async seek(p) { position = p; },
      async write(data) {
        const chunk = typeof data === "string" ? new TextEncoder().encode(data) : data;
        const next = new Uint8Array(Math.max(buffer.length, position + chunk.length));
        next.set(buffer); next.set(chunk, position);
        buffer = next; position += chunk.length;
      },
      async close() { file.bytes = buffer; }, // committed on close, like the real swap-file write
    };
  }
}

export class FakeDir {
  constructor() { this.kind = "directory"; this.children = new Map(); }
  async getDirectoryHandle(name, { create = false } = {}) {
    let child = this.children.get(name);
    if (!child) { if (!create) throw new NotFound(name); child = new FakeDir(); this.children.set(name, child); }
    if (child.kind !== "directory") { const e = new Error(name); e.name = "TypeMismatchError"; throw e; }
    return child;
  }
  async getFileHandle(name, { create = false } = {}) {
    let child = this.children.get(name);
    if (!child) { if (!create) throw new NotFound(name); child = new FakeFile(); this.children.set(name, child); }
    if (child.kind !== "file") { const e = new Error(name); e.name = "TypeMismatchError"; throw e; }
    return child;
  }
  async removeEntry(name) {
    if (!this.children.delete(name)) throw new NotFound(name);
  }
  async *entries() { for (const [name, handle] of this.children) yield [name, handle]; }
}
