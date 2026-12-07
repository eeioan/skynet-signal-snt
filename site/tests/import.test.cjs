const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const imports = require("../import.js");

const read = (name) =>
  fs.readFileSync(path.join(__dirname, "..", "data", name), "utf8");

test("расшифровка голоса превращается в визиты, ждущие разбора", () => {
  const result = imports.parse(read("import-sample-asr.json"));

  assert.equal(result.ok, true);
  assert.equal(result.kind, "asr");
  assert.equal(result.visits.length, 4);
  assert.equal(result.visits[0].analyzed, false);
  assert.equal(result.visits[0].village, "СНТ Дуплино");
  assert.equal(result.visits[0].date_label, "8 декабря");
  assert.equal(result.visits[0].weekday_label, "вторник");
  assert.equal(result.visits[0].turns[0].role, "Менеджер");
  assert.equal(result.errors.length, 0);
});

test("разобранная выгрузка приходит вместе с заявками", () => {
  const result = imports.parse(read("import-sample-analysis.json"));

  assert.equal(result.ok, true);
  assert.equal(result.kind, "analysis");
  assert.equal(result.visits.length, 2);
  assert.equal(result.visits[0].analyzed, true);
  assert.equal(result.requests.length, 1);
  assert.equal(result.requests[0].external_number, "5140");
});

test("чужой формат отклоняется с понятным текстом", () => {
  const result = imports.parse(JSON.stringify({ format: "whisper/json", visits: [] }));

  assert.equal(result.ok, false);
  assert.match(result.errors[0], /Неизвестный format/);
});

test("битый JSON не роняет разбор", () => {
  const result = imports.parse("{ визиты: нет }");

  assert.equal(result.ok, false);
  assert.match(result.errors[0], /не разбирается как JSON/);
});

test("смена без даты и посёлка называет, чего не хватает", () => {
  const result = imports.parse(JSON.stringify({
    format: imports.ASR,
    shifts: [{ shift_id: "x", visits: [] }]
  }));

  assert.equal(result.ok, false);
  assert.match(result.errors[0], /дата/);
});

test("повторная загрузка того же файла ничего не удваивает", () => {
  const first = imports.parse(read("import-sample-asr.json"));
  const once = imports.merge({ visits: [], requests: [] }, first);
  const twice = imports.merge(once, imports.parse(read("import-sample-asr.json")));

  assert.equal(once.added, 4);
  assert.equal(twice.added, 0);
  assert.equal(twice.duplicates, 4);
  assert.equal(twice.visits.length, 4);
});

test("две разные выгрузки складываются, а не затирают друг друга", () => {
  const asr = imports.merge({ visits: [], requests: [] },
    imports.parse(read("import-sample-asr.json")));
  const both = imports.merge(asr, imports.parse(read("import-sample-analysis.json")));

  assert.equal(both.visits.length, 6);
  assert.equal(both.requests.length, 1);
  assert.equal(both.added, 2);
});
