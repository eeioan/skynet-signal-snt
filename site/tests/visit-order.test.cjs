const test = require("node:test");
const assert = require("node:assert/strict");

const order = require("../visit-order.js");

test("visits are ordered from newest date to oldest", () => {
  const rows = [
    { visit_id: "old", date: "2026-06-08", started_at: "18:00" },
    { visit_id: "new", date: "2026-08-09", started_at: "10:00" },
    { visit_id: "middle", date: "2026-07-14", started_at: "12:00" }
  ];

  assert.deepEqual(
    rows.sort(order.newestFirst).map((row) => row.visit_id),
    ["new", "middle", "old"]
  );
});

test("later visits within the same day are shown first", () => {
  const rows = [
    { visit_id: "morning", date: "2026-08-09", started_at: "10:00" },
    { visit_id: "evening", date: "2026-08-09", started_at: "18:30" }
  ];

  assert.deepEqual(
    rows.sort(order.newestFirst).map((row) => row.visit_id),
    ["evening", "morning"]
  );
});
