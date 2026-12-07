const test = require("node:test");
const assert = require("node:assert/strict");

const accounts = require("../accounts.js");

const VILLAGES = [
  { name: "СНТ Кукуево" },
  { name: "СНТ Бурмалдеевка" },
  { name: "СНТ Дуплино" }
];

test("первым в списке идёт менеджер, дальше точки по алфавиту", () => {
  const list = accounts.list(VILLAGES);
  assert.deepEqual(list.map((item) => item.label), [
    "Менеджер",
    "Точка — Бурмалдеевка",
    "Точка — Дуплино",
    "Точка — Кукуево"
  ]);
  assert.equal(list[0].kind, "manager");
  assert.equal(list[1].village, "СНТ Бурмалдеевка");
});

test("точка видит только свой посёлок", () => {
  const list = accounts.list(VILLAGES);
  const point = accounts.find(list, "point:СНТ Дуплино");

  assert.equal(accounts.scope(point), "СНТ Дуплино");
  assert.equal(accounts.isManager(point), false);
  assert.equal(accounts.allows(point, { village: "СНТ Дуплино" }), true);
  assert.equal(accounts.allows(point, { village: "СНТ Кукуево" }), false);

  const rows = [
    { village: "СНТ Дуплино" }, { village: "СНТ Кукуево" }, { village: "СНТ Дуплино" }
  ];
  assert.equal(accounts.filter(point, rows).length, 2);
});

test("менеджер не режет выборку", () => {
  const list = accounts.list(VILLAGES);
  const manager = accounts.find(list, accounts.MANAGER_ID);

  assert.equal(accounts.scope(manager), "");
  assert.equal(accounts.isManager(manager), true);
  const rows = [{ village: "СНТ Дуплино" }, { village: "СНТ Кукуево" }];
  assert.equal(accounts.filter(manager, rows).length, 2);
});

test("неизвестный кабинет откатывается на первый", () => {
  const list = accounts.list(VILLAGES);
  assert.equal(accounts.find(list, "point:СНТ Выдуманное").id, accounts.MANAGER_ID);
});
