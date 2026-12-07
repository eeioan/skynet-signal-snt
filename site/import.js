/* Приём разговоров со стороны: разбор файла, проверка формата и склейка с тем,
   что в панели уже есть.

   Форматов два, и путаница между ними — главный источник ошибок, поэтому
   каждый подписан прямо в файле полем format:

   skynet-signal/conversations — то, что выходит после расшифровки голоса:
       смены, визиты, реплики с номерами. Разбора ещё нет, такие визиты
       попадают в панель с пометкой «ждёт разбора».

   skynet-signal/analysis — то, что выходит после разбора агентом: готовые
       карточки визитов и заявок. Попадают в панель целиком.

   Склейка идёт по visit_id: повторная загрузка того же файла ничего не
   удваивает. Подключается как SIGNAL_IMPORT и импортируется Node-тестами. */

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.SIGNAL_IMPORT = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var ASR = "skynet-signal/conversations";
  var ANALYSIS = "skynet-signal/analysis";

  var MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
                "августа", "сентября", "октября", "ноября", "декабря"];
  var WEEKDAYS = ["воскресенье", "понедельник", "вторник", "среда", "четверг",
                  "пятница", "суббота"];
  var ROLES = { manager: "Менеджер", visitor: "Посетитель",
                companion: "Пришёл вместе", bystander: "Голос из очереди" };

  function isDate(value) {
    return /^\d{4}-\d{2}-\d{2}$/.test(String(value || ""));
  }

  function dateLabel(value) {
    var parts = String(value).split("-").map(Number);
    return parts[2] + " " + MONTHS[parts[1] - 1];
  }

  function weekdayOf(value) {
    var parts = String(value).split("-").map(Number);
    return new Date(Date.UTC(parts[0], parts[1] - 1, parts[2])).getUTCDay();
  }

  /* Из сырой расшифровки делаем карточку визита без разбора. Поля разбора
     оставляем пустыми, а не выдуманными: пустое честнее придуманного. */
  function visitFromAsr(shift, raw) {
    var date = shift.date;
    var weekday = weekdayOf(date);
    var turns = (raw.turns || []).map(function (turn, index) {
      return {
        idx: turn.idx === undefined ? index : turn.idx,
        speaker: turn.speaker || "visitor",
        role: ROLES[turn.speaker] || "Посетитель",
        text: String(turn.text || "")
      };
    });
    return {
      visit_id: raw.visit_id,
      shift_id: shift.shift_id,
      village: shift.village,
      coverage: shift.coverage || "",
      date: date,
      date_label: dateLabel(date),
      weekday: (weekday + 6) % 7,
      weekday_label: WEEKDAYS[weekday],
      started_at: raw.started_at || "",
      manager: raw.manager || shift.manager || "",
      speakers: raw.speakers || [],
      turns: turns,
      analyzed: false,
      visit_type: "",
      visit_type_label: "",
      confidence: "",
      outcome: "",
      outcome_label: "",
      outcome_evidence: [],
      bucket: "",
      gaps: [],
      done_steps: 0,
      refusal_reasons: [],
      break_point: null,
      facts: [],
      overreach: null,
      mood: null,
      mood_label: "",
      source: "import"
    };
  }

  function checkVisit(visit, errors, where) {
    if (!visit || !visit.visit_id) {
      errors.push(where + ": у визита нет visit_id");
      return false;
    }
    if (!Array.isArray(visit.turns) || !visit.turns.length) {
      errors.push(visit.visit_id + ": нет реплик");
      return false;
    }
    return true;
  }

  function parse(text) {
    var errors = [];
    var payload;
    try {
      payload = JSON.parse(text);
    } catch (e) {
      return { ok: false, kind: "", visits: [], requests: [],
               errors: ["Файл не разбирается как JSON: " + e.message] };
    }
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      return { ok: false, kind: "", visits: [], requests: [],
               errors: ["Ожидался объект с полем format."] };
    }

    var format = payload.format;
    if (format !== ASR && format !== ANALYSIS) {
      return {
        ok: false, kind: "", visits: [], requests: [],
        errors: ['Неизвестный format: "' + (format || "не указан") +
                 '". Нужен "' + ASR + '" или "' + ANALYSIS + '".']
      };
    }

    var visits = [];
    var requests = [];

    if (format === ASR) {
      var shifts = payload.shifts;
      if (!Array.isArray(shifts) || !shifts.length) {
        errors.push("В файле нет ни одной смены (shifts).");
      }
      (shifts || []).forEach(function (shift, index) {
        var where = "смена " + (shift.shift_id || index + 1);
        if (!isDate(shift.date)) {
          errors.push(where + ": дата должна быть в виде 2026-12-08");
          return;
        }
        if (!shift.village) {
          errors.push(where + ": не указан посёлок (village)");
          return;
        }
        (shift.visits || []).forEach(function (raw) {
          if (!checkVisit(raw, errors, where)) return;
          visits.push(visitFromAsr(shift, raw));
        });
      });
    } else {
      if (!Array.isArray(payload.visits) || !payload.visits.length) {
        errors.push("В файле нет визитов (visits).");
      }
      (payload.visits || []).forEach(function (visit) {
        if (!checkVisit(visit, errors, "выгрузка")) return;
        if (!isDate(visit.date)) {
          errors.push(visit.visit_id + ": дата должна быть в виде 2026-12-08");
          return;
        }
        var copy = {};
        for (var key in visit) if (visit.hasOwnProperty(key)) copy[key] = visit[key];
        copy.source = "import";
        visits.push(copy);
      });
      (payload.requests || []).forEach(function (request) {
        if (!request || !request.visit_id) {
          errors.push("заявка без visit_id пропущена");
          return;
        }
        requests.push(request);
      });
    }

    return {
      ok: visits.length > 0,
      kind: format === ASR ? "asr" : "analysis",
      visits: visits,
      requests: requests,
      errors: errors
    };
  }

  /* Склейка. Визит, который уже есть, не добавляется второй раз — ни при
     повторной загрузке того же файла, ни при пересечении двух выгрузок. */
  function merge(base, incoming) {
    var visits = (base && base.visits ? base.visits : []).slice();
    var requests = (base && base.requests ? base.requests : []).slice();
    var known = {};
    visits.forEach(function (visit) { known[visit.visit_id] = true; });
    var knownRequests = {};
    requests.forEach(function (request) { knownRequests[request.request_id] = true; });

    var added = 0, duplicates = 0;
    (incoming && incoming.visits ? incoming.visits : []).forEach(function (visit) {
      if (known[visit.visit_id]) { duplicates++; return; }
      known[visit.visit_id] = true;
      visits.push(visit);
      added++;
    });
    (incoming && incoming.requests ? incoming.requests : []).forEach(function (request) {
      var id = request.request_id || request.visit_id;
      if (knownRequests[id]) return;
      knownRequests[id] = true;
      requests.push(request);
    });

    return { visits: visits, requests: requests, added: added, duplicates: duplicates };
  }

  function summary(result, merged) {
    var parts = [];
    parts.push("загружено визитов: " + merged.added);
    if (merged.duplicates) parts.push("уже были: " + merged.duplicates);
    if (result.kind === "asr") parts.push("ждут разбора агентом");
    if (result.requests.length) parts.push("заявок: " + result.requests.length);
    return parts.join(" · ");
  }

  return {
    ASR: ASR,
    ANALYSIS: ANALYSIS,
    parse: parse,
    merge: merge,
    summary: summary,
    visitFromAsr: visitFromAsr
  };
});
