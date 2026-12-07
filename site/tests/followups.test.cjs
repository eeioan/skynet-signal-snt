const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const followups = require("../followups.js");

const inbox = JSON.parse(
  fs.readFileSync(path.join(__dirname, "..", "data", "inbox.json"), "utf8")
);

test("телефон сводится к десяти цифрам в любой записи", () => {
  const same = "9112401108";
  assert.equal(followups.phoneKey("+7 911 240-11-08"), same);
  assert.equal(followups.phoneKey("8 (911) 240 11 08"), same);
  assert.equal(followups.phoneKey("89112401108"), same);
  assert.equal(followups.phoneKey("240-11-08"), "");
});

test("адрес сводится к улице и номеру", () => {
  const same = followups.addressKey("Садовая, дом 14");
  assert.equal(followups.addressKey("Улица Садовая, д. 14"), same);
  assert.equal(followups.addressKey("садовая 14"), same);
  assert.notEqual(followups.addressKey("Садовая, дом 29"), same);
});

test("срок выезда — два рабочих дня, выходные не считаются", () => {
  assert.equal(followups.dueDate("2026-12-07"), "2026-12-09"); // пн -> ср
  assert.equal(followups.dueDate("2026-12-04"), "2026-12-08"); // пт -> вт
  assert.equal(followups.dueDate("2026-12-05"), "2026-12-08"); // сб -> вт
});

test("претензия через неделю связывается с ранней заявкой", () => {
  const claims = followups.claims(inbox.visits, inbox.requests, {});
  const belov = claims.find((claim) => claim.earlier_number === "5102");

  assert.ok(belov, "претензия по обращению 5102 не найдена");
  assert.equal(belov.days, 7);
  assert.equal(belov.was_closed, true);
  assert.equal(belov.closed_at, "2026-12-03");
  assert.equal(belov.address, "Садовая, дом 14");
});

test("обе закрытые без выезда заявки попадают в косяки первыми", () => {
  const issues = followups.issues(inbox.visits, inbox.requests, {}, "2026-12-07");
  const claims = issues.filter((issue) => issue.kind === "claim_after_close");

  assert.equal(claims.length, 2);
  assert.equal(issues[0].kind, "claim_after_close");
  assert.ok(issues.some((issue) => issue.kind === "no_request"));
});

test("отметка оператора закрывает заявку и снимает просрочку", () => {
  const open = inbox.requests.find((request) => request.external_number === "5122");
  const marks = {};
  marks[open.request_id] = { done: true, at: "2026-12-08" };

  assert.equal(followups.isDone(open, {}), false);
  assert.equal(followups.isDone(open, marks), true);

  const before = followups.issues(inbox.visits, inbox.requests, {}, "2026-12-20");
  const after = followups.issues(inbox.visits, inbox.requests, marks, "2026-12-20");
  const overdue = (list) => list.filter((issue) => issue.kind === "overdue").length;

  assert.equal(overdue(after), overdue(before) - 1);
});

test("снятая оператором отметка возвращает заявку в работу", () => {
  const closed = inbox.requests.find((request) => request.external_number === "5102");
  const marks = {};
  marks[closed.request_id] = { done: false };

  assert.equal(followups.isDone(closed, {}), true);
  assert.equal(followups.isDone(closed, marks), false);
});

test("срок, названный вслух, читается из реплики", () => {
  assert.equal(followups.promisedDate("Мастер завтра с утра", "2026-12-07"), "2026-12-08");
  assert.equal(followups.promisedDate("Сегодня до вечера", "2026-12-07"), "2026-12-07");
  assert.equal(followups.promisedDate("Сделаем до второго декабря", "2026-11-30"), "2026-12-02");
  assert.equal(followups.promisedDate("Приедем 2026-12-11", "2026-12-07"), "2026-12-11");
  assert.equal(followups.promisedDate("Как-нибудь на днях", "2026-12-07"), "");
});

test("названный срок из прошлого месяца переносится на следующий год", () => {
  assert.equal(followups.promisedDate("до пятого января", "2026-12-28"), "2027-01-05");
});
