"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");

const { create, Sha256 } = require(path.join(__dirname, "../../web/static/upload_client.js"));

const enc = (text) => new TextEncoder().encode(text);
const sha = (bytes) => crypto.createHash("sha256").update(bytes).digest("hex");

function hashWith(chunks) {
  const hasher = new Sha256();
  for (const chunk of chunks) hasher.update(chunk);
  return hasher.hex();
}

test("Sha256 matches known vectors and is chunk-size independent", () => {
  assert.equal(hashWith([enc("abc")]), sha(enc("abc")));
  assert.equal(hashWith([]), sha(enc("")));
  const big = crypto.randomBytes(200_000);
  assert.equal(hashWith([big]), sha(big));
  assert.equal(
    hashWith([big.subarray(0, 70_001), big.subarray(70_001, 123_456), big.subarray(123_456)]),
    sha(big)
  );
});

function fakeFile(name, bytes) {
  return {
    name,
    size: bytes.length,
    lastModified: 1,
    slice: (a, b) => ({ arrayBuffer: async () => bytes.subarray(a, b).buffer.slice(
      bytes.byteOffset + a, bytes.byteOffset + Math.min(b, bytes.length)) }),
  };
}

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
    map,
  };
}

/** Fake server: records every request and answers like the real /api/uploads. */
function makeServer({ chunkSize, received = [], sessions = {} } = {}) {
  const calls = [];
  const state = { puts: [], completeBody: null, hold: null, status: 200 };
  const upload = (bytes) => ({
    id: "u1",
    filename: "r.fastq.gz",
    size: bytes.length,
    status: "receiving",
    chunk_size: chunkSize,
    chunk_count: Math.ceil(bytes.length / chunkSize),
    received,
  });
  let bytesRef = null;
  async function fetchImpl(url, options = {}) {
    calls.push({ url, method: options.method || "GET" });
    const json = (body, status = state.status) => ({
      status,
      ok: status >= 200 && status < 300,
      json: async () => body,
    });
    if (url === "/api/uploads" && options.method === "POST") return json({ upload: upload(bytesRef) }, 201);
    if (url.startsWith("/api/uploads/") && url.endsWith("/complete")) {
      state.completeBody = JSON.parse(options.body);
      return json({ upload: { id: "u1" } });
    }
    if (url.startsWith("/api/uploads/")) return json({ upload: sessions[url] || null }, sessions[url] ? 200 : 404);
    throw new Error("unexpected " + url);
  }
  class FakeXhr {
    constructor() {
      this.listeners = {};
      this.upload = { addEventListener: (name, fn) => (this.listeners["upload." + name] = fn) };
      this.headers = {};
    }
    open(method, url) { this.url = url; }
    setRequestHeader(key, value) { this.headers[key] = value; }
    addEventListener(name, fn) { this.listeners[name] = fn; }
    send(bytes) {
      state.puts.push({ url: this.url, length: bytes.length, csrf: this.headers["X-CSRF-Token"] });
      const finish = () => {
        this.status = state.status;
        this.responseText = JSON.stringify({ ok: true });
        this.listeners.load();
      };
      if (state.hold) state.hold.push(finish);
      else queueMicrotask(finish);
    }
  }
  return { fetchImpl, FakeXhr, calls, state, setBytes: (b) => (bytesRef = b) };
}

test("uploadFile uploads each chunk and completes with the file sha256", async () => {
  const bytes = crypto.randomBytes(2500);
  const server = makeServer({ chunkSize: 1000 });
  server.setBytes(bytes);
  const storage = memoryStorage();
  const client = create({
    csrf: "tok",
    fetchImpl: server.fetchImpl,
    XMLHttpRequestImpl: server.FakeXhr,
    storage,
  });
  const progress = [];
  const id = await client.uploadFile("r1", fakeFile("r.fastq.gz", bytes), (n) => progress.push(n));
  assert.equal(id, "u1");
  assert.deepEqual(server.state.puts.map((p) => p.length), [1000, 1000, 500]);
  assert.ok(server.state.puts.every((p) => p.csrf === "tok"));
  assert.equal(server.state.completeBody.sha256, sha(bytes));
  assert.equal(storage.map.size, 1);
  client.forgetSession("r1", fakeFile("r.fastq.gz", bytes));
  assert.equal(storage.map.size, 0);
});

test("uploadFile skips already received chunks but still hashes them", async () => {
  const bytes = crypto.randomBytes(2500);
  const server = makeServer({ chunkSize: 1000, received: [0, 1] });
  server.setBytes(bytes);
  const client = create({
    csrf: "tok",
    fetchImpl: server.fetchImpl,
    XMLHttpRequestImpl: server.FakeXhr,
    storage: memoryStorage(),
  });
  await client.uploadFile("r1", fakeFile("r.fastq.gz", bytes));
  assert.deepEqual(server.state.puts.map((p) => p.length), [500]);
  assert.equal(server.state.completeBody.sha256, sha(bytes));
});

test("a remembered session is reused when it still matches the file", async () => {
  const bytes = crypto.randomBytes(900);
  const file = fakeFile("r.fastq.gz", bytes);
  const server = makeServer({
    chunkSize: 1000,
    sessions: {
      "/api/uploads/u1": {
        id: "u1", filename: "r.fastq.gz", size: bytes.length, status: "completed",
        chunk_size: 1000, chunk_count: 1, received: [0],
      },
    },
  });
  server.setBytes(bytes);
  const storage = memoryStorage();
  const client = create({ csrf: "t", fetchImpl: server.fetchImpl, XMLHttpRequestImpl: server.FakeXhr, storage });
  storage.setItem(client.storageKey("r1", file), "u1");
  assert.equal(await client.uploadFile("r1", file), "u1");
  assert.equal(server.state.puts.length, 0);
  assert.ok(!server.calls.some((c) => c.method === "POST"));
});

test("cancelUploads aborts an in-flight chunk", async () => {
  const bytes = crypto.randomBytes(2500);
  const server = makeServer({ chunkSize: 1000 });
  server.setBytes(bytes);
  server.state.hold = [];
  const client = create({
    csrf: "t", fetchImpl: server.fetchImpl, XMLHttpRequestImpl: server.FakeXhr, storage: memoryStorage(),
  });
  const pending = client.uploadFile("r1", fakeFile("r.fastq.gz", bytes));
  const outcome = pending.then(() => null, (error) => error);
  while (server.state.hold.length === 0) await new Promise((r) => setImmediate(r));
  client.cancelUploads();
  server.state.hold.shift()();
  const error = await outcome;
  assert.ok(error && error.aborted, "expected an aborted error");
  assert.equal(server.state.puts.length, 1);
});

test("401 sends the user to login", async () => {
  let redirected = 0;
  const client = create({
    csrf: "t",
    fetchImpl: async () => ({ status: 401, ok: false, json: async () => ({}) }),
    onUnauthorized: () => (redirected += 1),
    storage: memoryStorage(),
  });
  await assert.rejects(client.api("/api/jobs"), /登录状态已失效/);
  assert.equal(redirected, 1);
});

test("api surfaces the server error text", async () => {
  const client = create({
    csrf: "t",
    fetchImpl: async () => ({ status: 400, ok: false, json: async () => ({ error: "坏了" }) }),
    storage: memoryStorage(),
  });
  await assert.rejects(client.postJson("/x", {}), /坏了/);
});
