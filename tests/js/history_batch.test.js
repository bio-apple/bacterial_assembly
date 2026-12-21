"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const vm = require("node:vm");

const sandbox = { window: {}, globalThis: {}, console };
vm.createContext(sandbox);
vm.runInContext(
  require("node:fs").readFileSync(
    path.join(__dirname, "../../web/static/history_batch.js"),
    "utf8"
  ),
  sandbox
);
const HistoryBatch = sandbox.window.HistoryBatch;

test("selectionSummary counts rerun and cancel separately", () => {
  const items = [
    { id: "a", checked: true, canRerun: true, canCancel: false },
    { id: "b", checked: true, canRerun: false, canCancel: true },
    { id: "c", checked: false, canRerun: true, canCancel: true },
  ];
  const summary = HistoryBatch.selectionSummary(items);
  assert.equal(summary.selected, 2);
  assert.equal(summary.rerun, 1);
  assert.equal(summary.cancel, 1);
});

test("eligibleIds respects action flags", () => {
  const items = [
    { id: "a", checked: true, canRerun: true, canCancel: false },
    { id: "b", checked: true, canRerun: false, canCancel: true },
  ];
  assert.deepEqual(HistoryBatch.eligibleIds(items, "rerun"), ["a"]);
  assert.deepEqual(HistoryBatch.eligibleIds(items, "cancel"), ["b"]);
});

test("run batches cancel without waiting for terminal status", async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, method: init && init.method });
    return { ok: true, status: 200, json: async () => ({}) };
  };
  const result = await HistoryBatch.run("cancel", ["id-1", "id-2"], {
    fetchImpl,
    csrf: "t",
    sleep: async () => {},
    terminalStatuses: ["succeeded"],
  });
  assert.equal(result.succeeded, 2);
  assert.equal(result.failures.length, 0);
  assert.equal(calls.length, 2);
  assert.match(calls[0].url, /\/cancel$/);
});

test("run calls fetch without binding it to the deps object", async () => {
  const deps = {
    csrf: "t",
    sleep: async () => {},
    terminalStatuses: ["succeeded"],
    fetchImpl: function fetchImpl(url, init) {
      if (this === deps) {
        throw new TypeError("Failed to execute 'fetch' on 'Window': Illegal invocation");
      }
      if (init && init.method === "POST") {
        return Promise.resolve({
          ok: true,
          status: 202,
          json: async () => ({ job: { id: "new-job" } }),
        });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ job: { status: "succeeded", status_label: "已完成" } }),
      });
    },
  };
  const result = await HistoryBatch.run("rerun", ["old"], deps);
  assert.equal(result.succeeded, 1);
  assert.equal(result.failures.length, 0);
});

test("run rerun waits for new job terminal state", async () => {
  let polls = 0;
  const fetchImpl = async (url, init) => {
    if (init && init.method === "POST") {
      return { ok: true, status: 200, json: async () => ({ job: { id: "new-job" } }) };
    }
    polls += 1;
    const status = polls < 2 ? "running" : "succeeded";
    return {
      ok: true,
      status: 200,
      json: async () => ({ job: { status, status_label: status } }),
    };
  };
  const result = await HistoryBatch.run("rerun", ["old"], {
    fetchImpl,
    csrf: "t",
    sleep: async () => {},
    terminalStatuses: ["succeeded", "failed", "cancelled", "partial_success"],
    pollMs: 0,
  });
  assert.equal(result.succeeded, 1);
  assert.ok(polls >= 2);
});