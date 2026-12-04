const test = require("node:test");
const assert = require("node:assert/strict");

const range = require("../date-range.js");

test("bounds ignores invalid dates and returns dataset edges", () => {
  assert.deepEqual(
    range.bounds([{ date: "2026-06-11" }, { date: "bad" }, { date: "2026-06-08" }]),
    { min: "2026-06-08", max: "2026-06-11" }
  );
});

test("date range includes both selected boundary days", () => {
  assert.equal(range.includes("2026-06-10", "2026-06-10", "2026-06-12"), true);
  assert.equal(range.includes("2026-06-12", "2026-06-10", "2026-06-12"), true);
  assert.equal(range.includes("2026-06-13", "2026-06-10", "2026-06-12"), false);
});

test("moving start after end moves end to the same day", () => {
  assert.deepEqual(
    range.normalize("2026-06-20", "2026-06-12", "2026-06-01", "2026-06-30", "start"),
    { start: "2026-06-20", end: "2026-06-20" }
  );
});

test("moving end before start moves start to the same day", () => {
  assert.deepEqual(
    range.normalize("2026-06-20", "2026-06-12", "2026-06-01", "2026-06-30", "end"),
    { start: "2026-06-12", end: "2026-06-12" }
  );
});
