const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const review = require("../script-review.js");

const read = (name) =>
  fs.readFileSync(path.join(__dirname, "..", "data", name), "utf8");

const script = JSON.parse(read("script.json"));
const dataset = JSON.parse(read("dataset.json"));

const TEXT = [
  "## Приветствие",
  "Обязательно: поздороваться и назвать компанию",
  "Зачем: человек должен понимать, с кем говорит",
  "- Здравствуйте, SkyNet!",
  "",
  "2. Адрес подключения",
  "Обязательно: уточнить СНТ, улицу и номер участка",
  "- Назовите улицу и участок",
  "",
  "Осмотр линии дроном",
  "Обязательно: предложить облёт участка",
  "Зачем: обрыв на вводе видно до выезда бригады"
].join("\n");

test("эталонный скрипт читается и сохраняет этапы", () => {
  const result = review.parse(JSON.stringify(script));

  assert.equal(result.ok, true);
  assert.equal(result.kind, "json");
  assert.equal(result.script.stages.length, script.stages.length);
  assert.equal(result.script.stages[0].id, "greeting");
  assert.ok(result.script.stages.some((stage) => stage.objections.length));
});

test("чужой формат и пустой файл отклоняются с понятным текстом", () => {
  assert.match(
    review.parse(JSON.stringify({ format: "sales/script", stages: [] })).errors[0],
    /Неизвестный format/
  );
  assert.match(review.parse("   ").errors[0], /пустой/);
  assert.match(review.parse("{ этапы: нет }").errors[0], /не разбирается как JSON/);
});

test("текстовый скрипт разбирается на этапы и получает id таксономии", () => {
  const result = review.parse(TEXT);

  assert.equal(result.ok, true);
  assert.equal(result.kind, "text");
  assert.deepEqual(result.script.stages.map((s) => s.id),
    ["greeting", "address", "stage_3"]);
  assert.equal(result.script.stages[0].must, "поздороваться и назвать компанию");
  assert.equal(result.script.stages[0].phrases[0], "Здравствуйте, SkyNet!");
  assert.equal(result.script.stages[2].name, "Осмотр линии дроном");
});

test("сплошной текст без заголовков объясняет, как оформить файл", () => {
  const result = review.parse("Менеджер должен быть вежливым и внимательным.");

  assert.equal(result.ok, false);
  assert.match(result.errors[0], /заголовк/);
});

test("all_business не вменяет шаг тем, кто зашёл поговорить", () => {
  const stage = { applies_to: ["all_business"] };
  const scope = review.appliesTo(stage, script.visit_types);

  assert.equal(scope.new_connection, 1);
  assert.equal(scope.small_talk, undefined);
  assert.equal(review.appliesTo({ applies_to: ["all"] }, script.visit_types).small_talk, 1);
});

test("слабое место считается долей от применимых разговоров", () => {
  const spots = review.weakSpots(script, dataset.visits, script.visit_types);
  const summary = spots.find((spot) => spot.id === "summary");

  assert.equal(spots.length, script.stages.length);
  assert.equal(summary.analyzed, true);
  assert.equal(summary.failed, summary.missed + summary.partial);
  assert.equal(summary.rate, Math.round((100 * summary.failed) / summary.applicable));
  assert.ok(summary.applicable < dataset.visits.length,
    "шаг не может быть применим ко всем визитам, включая болтовню");
  assert.ok(spots[0].failed >= spots[spots.length - 1].failed,
    "список идёт от самых частых провалов");
});

test("шаг из нового скрипта помечается как неизвестный агенту", () => {
  const loaded = review.parse(TEXT).script;
  const spots = review.weakSpots(loaded, dataset.visits, script.visit_types, script.stages);
  const drone = spots.find((spot) => spot.id === "stage_3");
  const greeting = spots.find((spot) => spot.id === "greeting");

  assert.equal(drone.analyzed, false);
  assert.equal(drone.failed, 0);
  assert.equal(greeting.analyzed, true);
});

test("шаг без единого провала остаётся разобранным, а не исчезает из статистики", () => {
  /* В gaps попадают только провалы. Если считать по ним, идеально пройденный
     шаг выглядел бы так же, как шаг, которого агент не знает. */
  const clean = dataset.visits.filter(
    (visit) => visit.analyzed && !(visit.gaps || []).some((gap) => gap.step_id === "greeting")
  );
  const spots = review.weakSpots(script, clean, script.visit_types, script.stages);
  const greeting = spots.find((spot) => spot.id === "greeting");

  assert.equal(greeting.analyzed, true);
  assert.equal(greeting.failed, 0);
  assert.equal(greeting.rate, 0);
  assert.ok(greeting.applicable > 0);
});

test("по гео видно, чем посёлок отличается от среднего", () => {
  const notes = review.geoNotes(script, dataset.visits, script.visit_types, script.stages);
  const kukuevo = notes.find((row) => row.village === "СНТ Кукуево");

  assert.equal(notes.length, 3);
  assert.ok(kukuevo.visits > 0);
  assert.equal(kukuevo.conversion, Math.round((100 * kukuevo.sold) / kukuevo.business));
  assert.ok(kukuevo.notes.length, "у Кукуева есть отличия от среднего");
  kukuevo.notes.forEach((note) => {
    assert.ok(Math.abs(note.delta) >= 10, "мелкие отклонения не показываем");
    assert.ok(note.applicable >= 8, "три визита — это не особенность посёлка");
    assert.equal(note.delta, note.rate - note.average);
  });
});

test("выгрузка для агента совпадает с тем, что панель прочитала", () => {
  const payload = review.toPayload(review.parse(JSON.stringify(script)).script);

  assert.equal(payload.format, review.FORMAT);
  assert.deepEqual(payload.stages.map((s) => s.id), script.stages.map((s) => s.id));
  assert.deepEqual(payload.visit_types, script.visit_types);
  assert.equal(JSON.stringify(review.parse(JSON.stringify(payload)).script.stages),
    JSON.stringify(review.parse(JSON.stringify(script)).script.stages));
});

test("сводка называет число этапов и слабых мест", () => {
  const spots = review.weakSpots(script, dataset.visits, script.visit_types);

  assert.match(review.summary(script, spots), /15 этапов/);
  assert.match(review.summary(script, spots), /слабых мест/);
});
