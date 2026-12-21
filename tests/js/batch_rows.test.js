"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const staticDir = path.join(__dirname, "../../web/static");
const sandbox = { window: {}, console, URLSearchParams };
vm.createContext(sandbox);
for (const file of ["submission_contract.js", "batch_rows.js"]) {
  vm.runInContext(fs.readFileSync(path.join(staticDir, file), "utf8"), sandbox);
}
const { BatchRows, SubmissionContract } = sandbox.window;

test("buildSubmissionBody merges defaults, overrides and spades options", () => {
  const row = { sampleId: "S1", overrides: { species_name: "E. coli", notes: "" } };
  const body = BatchRows.buildSubmissionBody(row, {
    defaults: { species_name: "default", platform: "Illumina", notes: "batch note" },
    assemblerOrder: ["spades", "megahit"],
    r1Id: "a",
    r2Id: "b",
    spadesKmers: " 21,33 ",
    spadesCareful: true,
  });
  assert.equal(body.get("sample"), "S1");
  assert.equal(body.get("species_name"), "E. coli");
  assert.equal(body.get("notes"), "batch note");
  assert.equal(body.get("platform"), "Illumina");
  assert.deepEqual(body.getAll("assembler"), ["spades", "megahit"]);
  assert.equal(body.get("assembler_order"), JSON.stringify(["spades", "megahit"]));
  assert.equal(body.get("r1_session"), "a");
  assert.equal(body.get("r2_session"), "b");
  assert.equal(body.get("spades_kmers"), "21,33");
  assert.equal(body.get("spades_careful"), "on");
});

test("spades options are omitted when spades is not selected", () => {
  const body = BatchRows.buildSubmissionBody(
    { sampleId: "S1" },
    { defaults: {}, assemblerOrder: ["megahit"], r1Id: "a", r2Id: "b", spadesKmers: "21", spadesCareful: true }
  );
  assert.equal(body.has("spades_kmers"), false);
  assert.equal(body.has("spades_careful"), false);
});

test("opensHistoryAfterAdmit only after every pending row is accepted", () => {
  assert.equal(BatchRows.opensHistoryAfterAdmit({ admitted: 2, failed: 0, aborted: false }), true);
  assert.equal(BatchRows.opensHistoryAfterAdmit({ admitted: 1, failed: 1, aborted: false }), false);
  assert.equal(BatchRows.opensHistoryAfterAdmit({ admitted: 0, failed: 0, aborted: false }), false);
  assert.equal(BatchRows.opensHistoryAfterAdmit({ admitted: 1, failed: 0, aborted: true }), false);
});

test("the contract validates sample ids and k-mer lists", () => {
  assert.equal(SubmissionContract.sampleIdValid("S1.a_b-2"), true);
  assert.equal(SubmissionContract.sampleIdValid("-x"), false);
  for (const ok of ["21", "21,33,127"]) assert.equal(SubmissionContract.kmerTextValid(ok), true, ok);
  for (const bad of ["", "22", "129", "21,", "0", "21,32", "a"]) {
    assert.equal(SubmissionContract.kmerTextValid(bad), false, bad);
  }
});
