/* Скрипт обслуживания: разбор файла со скриптом и поиск слабых мест по уже
   разобранным разговорам.

   Слабое место здесь — не мнение, а доля: сколько раз шаг был применим к визиту
   и сколько раз агент отметил его пропущенным или выполненным наполовину.
   Применимость берётся из самого скрипта (applies_to), поэтому «не спросил
   адрес» не вменяется человеку, зашедшему поговорить про клубнику.

   Гео-особенность — это отклонение посёлка от среднего по тому же шагу. Один
   и тот же скрипт в Кукуеве и Дуплине ломается в разных местах, и возить туда
   одинаковый инструктаж бессмысленно.

   Форматов загрузки два:
   skynet-signal/script — JSON, который выгружает tools/export_script.py и
       принимает tools/import_script.py. Только он едет обратно к агенту.
   текст — скрипт, как его присылает заказчик: заголовок этапа, под ним строки
       «Обязательно:», «Зачем:» и фразы списком. Разбирается на этапы, но без
       id из таксономии агента, поэтому статистика по таким шагам появится
       только после перезапуска разбора.

   Подключается как SIGNAL_SCRIPT_REVIEW и импортируется Node-тестами. */

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.SIGNAL_SCRIPT_REVIEW = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var FORMAT = "skynet-signal/script";
  var GAP = { missed: 1, partial: 1 };
  /* Служебные слова applies_to из config/script.yaml. */
  var SMALL_TALK = ["small_talk", "not_a_visit"];

  function businessTypes(types) {
    return Object.keys(types || {}).filter(function (key) {
      return SMALL_TALK.indexOf(key) === -1;
    });
  }

  /* Разворачивает all / all_business в явный список типов визита. */
  function appliesTo(stage, types) {
    var list = stage.applies_to || ["all_business"];
    var out = {};
    list.forEach(function (key) {
      if (key === "all") Object.keys(types || {}).forEach(function (t) { out[t] = 1; });
      else if (key === "all_business") businessTypes(types).forEach(function (t) { out[t] = 1; });
      else out[key] = 1;
    });
    return out;
  }

  /* ---- разбор загруженного скрипта ------------------------------------- */

  function fromJson(payload) {
    var errors = [];
    if (payload.format !== FORMAT) {
      return { ok: false, errors: ["Неизвестный format: " + JSON.stringify(payload.format) +
        ". Панель читает " + FORMAT + " или обычный текст."] };
    }
    var stages = payload.stages;
    if (!stages || !stages.length) return { ok: false, errors: ["В файле нет ни одного этапа."] };

    var seen = {};
    var out = [];
    stages.forEach(function (stage, i) {
      var id = String((stage && stage.id) || "").trim();
      if (!id) { errors.push("У этапа " + (i + 1) + " нет id."); return; }
      if (seen[id]) { errors.push("Этап " + id + " встречается дважды."); return; }
      seen[id] = 1;
      out.push({
        id: id,
        name: stage.name || id,
        must: stage.must || "",
        applies_to: stage.applies_to || ["all_business"],
        phrases: stage.phrases || [],
        why: stage.why || "",
        objections: stage.objections || []
      });
    });
    if (!out.length) return { ok: false, errors: errors };

    return {
      ok: true,
      kind: "json",
      errors: errors,
      script: {
        format: FORMAT,
        version: payload.version || 1,
        source: payload.source || "загруженный файл",
        stages: out,
        visit_types: payload.visit_types || {},
        outcomes: payload.outcomes || {},
        deviations: payload.deviations || {}
      }
    };
  }

  /* Заголовок этапа: «## Имя», «3. Имя», «Этап 3: Имя» или просто строка. */
  var HEAD_RE = /^(#{1,6}\s*|\d+[.)]\s*|Этап\s*\d*[:.]?\s*)?(.+?)\s*$/i;
  var MUST_RE = /^(?:обязательно|надо|нужно|требуется|что сделать)\s*[:—-]\s*(.+)$/i;
  var WHY_RE = /^(?:зачем|почему|смысл)\s*[:—-]\s*(.+)$/i;
  var PHRASE_RE = /^(?:[-*•]|фраза\s*[:—-])\s*(.+)$/i;

  /* id для этапа из текста: латиницей, чтобы совпадать с таксономией агента,
     если заказчик назвал этап привычным словом. */
  var ID_HINTS = [
    [/приветств|здорова/i, "greeting"],
    [/имя|как обращат/i, "identify"],
    [/адрес|участ/i, "address"],
    [/баз|лицев|абонент/i, "account_check"],
    [/проблем|суть|что случ/i, "problem"],
    [/потребн|задач|выявл/i, "needs"],
    [/предлож|оффер|решени/i, "offer"],
    [/стоимост|цен|тариф/i, "cost_clarity"],
    [/абонемент|сезон/i, "subscription"],
    [/возраж/i, "objection"],
    [/заявк|обращени|тикет/i, "ticket"],
    [/контакт|телефон/i, "contact"],
    [/рекоменд|сарафан/i, "referral_capture"],
    [/не по делу|болтов/i, "wrap_offtopic"],
    [/итог|резюм|следующий шаг/i, "summary"]
  ];

  function guessId(name, index, taken) {
    var hint = "";
    ID_HINTS.some(function (pair) {
      if (pair[0].test(name) && !taken[pair[1]]) { hint = pair[1]; return true; }
      return false;
    });
    var id = hint || ("stage_" + (index + 1));
    while (taken[id]) id = id + "_" + (index + 1);
    return id;
  }

  function fromText(text) {
    var lines = String(text).split(/\r?\n/);
    var stages = [];
    var taken = {};
    var current = null;

    lines.forEach(function (raw) {
      var line = raw.trim();
      if (!line) return;
      var must = MUST_RE.exec(line);
      var why = WHY_RE.exec(line);
      var phrase = PHRASE_RE.exec(line);

      if (current && must) { current.must = must[1]; return; }
      if (current && why) { current.why = why[1]; return; }
      if (current && phrase) { current.phrases.push(phrase[1].replace(/^[«"]|[»"]$/g, "")); return; }

      var head = HEAD_RE.exec(line);
      var marked = !!(head && head[1]);
      /* Заголовком считаем короткую строку без точки на конце. Строку без
         «#» и без номера — только когда предыдущий этап уже описан: иначе
         обычное описание под заголовком станет новым этапом. */
      var title = head ? head[2] : "";
      var looksLikeHead = head && title.length <= 80 && !/[.!?]$/.test(title) &&
        (marked || !current || current.must);
      if (looksLikeHead) {
        current = { name: title, must: "", applies_to: ["all_business"],
                    phrases: [], why: "", objections: [] };
        stages.push(current);
        return;
      }
      if (current && !current.must) current.must = line;
      else if (current) current.why = current.why ? current.why + " " + line : line;
    });

    if (!stages.length) {
      return { ok: false, errors: ["В тексте не нашлось ни одного этапа. " +
        "Начните каждый этап отдельной строкой-заголовком, под ней — строки " +
        "«Обязательно: …», «Зачем: …» и фразы списком через дефис."] };
    }

    stages.forEach(function (stage, i) {
      stage.id = guessId(stage.name, i, taken);
      taken[stage.id] = 1;
    });

    return {
      ok: true,
      kind: "text",
      errors: [],
      script: {
        format: FORMAT,
        version: 1,
        source: "текстовый файл",
        stages: stages,
        visit_types: {},
        outcomes: {},
        deviations: {}
      }
    };
  }

  function parse(text) {
    var trimmed = String(text == null ? "" : text).trim();
    if (!trimmed) return { ok: false, errors: ["Файл пустой."] };
    if (trimmed.charAt(0) === "{") {
      var payload;
      try {
        payload = JSON.parse(trimmed);
      } catch (e) {
        return { ok: false, errors: ["Файл не разбирается как JSON: " + e.message] };
      }
      return fromJson(payload);
    }
    return fromText(trimmed);
  }

  /* ---- слабые места ----------------------------------------------------- */

  function round(part, whole) {
    return whole ? Math.round((100 * part) / whole) : 0;
  }

  /* Какие шаги агент вообще умеет разбирать. В gaps попадают только провалы,
     поэтому «шага нет в провалах» и «агент про шаг не знает» — разные вещи:
     идеально пройденный шаг иначе выглядел бы неразобранным. */
  function knownIds(known) {
    var out = {};
    (known || []).forEach(function (item) {
      var id = typeof item === "string" ? item : (item && item.id);
      if (id) out[id] = 1;
    });
    return out;
  }

  /* Для каждого этапа: к скольким разобранным визитам он применим и в скольких
     из них агент отметил пропуск или половинчатое выполнение. */
  function weakSpots(script, visits, types, known) {
    var taxonomy = (types && Object.keys(types).length)
      ? types
      : (script.visit_types && Object.keys(script.visit_types).length ? script.visit_types : null);

    var analyzed = (visits || []).filter(function (v) { return v.analyzed; });
    /* Если таксономии нет ни в скрипте, ни снаружи, собираем её из данных:
       иначе applies_to: [all] развернуть не во что. */
    if (!taxonomy) {
      taxonomy = {};
      analyzed.forEach(function (v) { if (v.visit_type) taxonomy[v.visit_type] = v.visit_type; });
    }

    var agentKnows = knownIds(known);
    var hasKnownList = Object.keys(agentKnows).length > 0;

    return script.stages.map(function (stage) {
      var scope = appliesTo(stage, taxonomy);
      var applicable = 0;
      var missed = 0;
      var partial = 0;
      var seen = hasKnownList ? !!agentKnows[stage.id] : false;
      var byVillage = {};
      var examples = [];

      analyzed.forEach(function (visit) {
        if (!scope[visit.visit_type]) return;
        applicable += 1;
        var village = byVillage[visit.village] ||
          (byVillage[visit.village] = { village: visit.village, applicable: 0, failed: 0 });
        village.applicable += 1;

        var hit = null;
        (visit.gaps || []).forEach(function (gap) {
          if (gap.step_id === stage.id) hit = gap;
        });
        /* Без списка известных шагов остаётся единственная зацепка: шаг
           встретился в разборе хотя бы раз. */
        if (hit && !hasKnownList) seen = true;
        if (hit && GAP[hit.status]) {
          if (hit.status === "missed") missed += 1; else partial += 1;
          village.failed += 1;
          if (examples.length < 6) {
            examples.push({ visit_id: visit.visit_id, village: visit.village,
                            date: visit.date, comment: hit.comment || "" });
          }
        }
      });

      var failed = missed + partial;
      var villages = Object.keys(byVillage).sort().map(function (name) {
        var row = byVillage[name];
        row.rate = round(row.failed, row.applicable);
        return row;
      });

      return {
        id: stage.id,
        name: stage.name,
        must: stage.must,
        why: stage.why,
        phrases: stage.phrases || [],
        objections: stage.objections || [],
        applicable: applicable,
        missed: missed,
        partial: partial,
        failed: failed,
        rate: round(failed, applicable),
        /* Шага нет в разборе: либо он только что приехал с новым скриптом,
           либо агент его ни разу не применил. */
        analyzed: seen,
        villages: villages,
        examples: examples
      };
    }).sort(function (a, b) {
      if (b.failed !== a.failed) return b.failed - a.failed;
      return b.rate - a.rate;
    });
  }

  /* ---- особенности по гео ----------------------------------------------- */

  /* Отклонение посёлка от среднего по шагу. Берём только заметные: шаг должен
     встречаться в посёлке хотя бы MIN_CASES раз, иначе это шум из трёх визитов. */
  var MIN_CASES = 8;
  var MIN_DELTA = 10;

  function geoNotes(script, visits, types, known) {
    var spots = weakSpots(script, visits, types, known);
    var analyzed = (visits || []).filter(function (v) { return v.analyzed; });
    var byVillage = {};

    analyzed.forEach(function (visit) {
      var row = byVillage[visit.village] || (byVillage[visit.village] = {
        village: visit.village, visits: 0, business: 0, sold: 0, failed: 0,
        coverage: visit.coverage || "", notes: []
      });
      row.visits += 1;
      if (visit.bucket && visit.bucket !== "noise") {
        row.business += 1;
        if (visit.bucket === "sold") row.sold += 1;
        if (visit.bucket === "failed") row.failed += 1;
      }
    });

    spots.forEach(function (spot) {
      if (!spot.applicable) return;
      spot.villages.forEach(function (local) {
        if (local.applicable < MIN_CASES) return;
        var delta = local.rate - spot.rate;
        if (Math.abs(delta) < MIN_DELTA) return;
        var row = byVillage[local.village];
        if (!row) return;
        row.notes.push({
          id: spot.id, name: spot.name, rate: local.rate, average: spot.rate,
          delta: delta, applicable: local.applicable, failed: local.failed
        });
      });
    });

    return Object.keys(byVillage).sort().map(function (name) {
      var row = byVillage[name];
      row.conversion = round(row.sold, row.business);
      row.loss = round(row.failed, row.business);
      row.notes.sort(function (a, b) { return Math.abs(b.delta) - Math.abs(a.delta); });
      return row;
    });
  }

  /* Короткая сводка для шапки вкладки. */
  function summary(script, spots) {
    var weak = (spots || []).filter(function (s) { return s.analyzed && s.rate >= 25; }).length;
    var fresh = (spots || []).filter(function (s) { return !s.analyzed; }).length;
    var parts = [script.stages.length + " " +
      (script.stages.length % 10 === 1 && script.stages.length % 100 !== 11 ? "этап" :
       (script.stages.length % 10 >= 2 && script.stages.length % 10 <= 4 &&
        (script.stages.length % 100 < 10 || script.stages.length % 100 >= 20) ? "этапа" : "этапов"))];
    if (weak) parts.push("слабых мест: " + weak);
    if (fresh) parts.push("ждут разбора: " + fresh);
    return parts.join(" · ");
  }

  /* Обратно в формат, который принимает tools/import_script.py. */
  function toPayload(script) {
    return {
      format: FORMAT,
      version: script.version || 1,
      source: script.source || "панель",
      stages: script.stages.map(function (stage) {
        var item = {
          id: stage.id, name: stage.name, must: stage.must,
          applies_to: stage.applies_to || ["all_business"],
          phrases: stage.phrases || [], why: stage.why || ""
        };
        if (stage.objections && stage.objections.length) item.objections = stage.objections;
        return item;
      }),
      visit_types: script.visit_types || {},
      outcomes: script.outcomes || {},
      deviations: script.deviations || {}
    };
  }

  return {
    FORMAT: FORMAT,
    parse: parse,
    knownIds: knownIds,
    appliesTo: appliesTo,
    weakSpots: weakSpots,
    geoNotes: geoNotes,
    summary: summary,
    toPayload: toPayload
  };
});
