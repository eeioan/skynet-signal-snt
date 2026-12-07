/* Панель руководителя. Ванильный JS, без сборки и без сети: страница должна
   открываться двойным щелчком по index.html. Данные приходят из data/dataset.js
   как window.SIGNAL_DATA — локальный fetch браузер запрещает.

   Три источника разговоров, и их намеренно видно по отдельности:
     dataset.js — учебные 408 консультаций, на них считается качество разбора;
     inbox.js   — смены, загруженные после него;
     localStorage — то, что занесли через окно импорта в этом браузере. */

(function () {
  "use strict";

  var D = window.SIGNAL_DATA;
  if (!D) {
    document.getElementById("nodata").hidden = false;
    return;
  }

  var dateRange = window.SIGNAL_DATE_RANGE;
  var visitOrder = window.SIGNAL_VISIT_ORDER;
  var accountsApi = window.SIGNAL_ACCOUNTS;
  var followups = window.SIGNAL_FOLLOWUPS;
  var importApi = window.SIGNAL_IMPORT;
  if (!dateRange || !visitOrder || !accountsApi || !followups || !importApi) {
    document.getElementById("nodata").hidden = false;
    return;
  }

  var COLORS = {
    sold: "#1f5fd6", handled: "#4b7bbf", clean: "#2e9e6b",
    undersold: "#d9a227", failed: "#d4452f", oversold: "#8a5bd6", noise: "#aab1bb"
  };
  var BUCKET = {};
  D.buckets_meta.forEach(function (b) { BUCKET[b.key] = b; });

  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };
  var TODAY = new Date().toISOString().slice(0, 10);
  /* «1 заявка, 2 заявки, 5 заявок» — иначе счётчики читаются как машинные. */
  function plural(n, one, few, many) {
    var mod100 = n % 100;
    if (mod100 > 10 && mod100 < 20) return many;
    var mod10 = n % 10;
    if (mod10 === 1) return one;
    if (mod10 >= 2 && mod10 <= 4) return few;
    return many;
  }

  /* ---- хранилище браузера --------------------------------------------- */

  /* Всё, что оператор делает руками — выбранный кабинет, отметки о
     выполнении, загруженные файлы, ключ GigaChat, — живёт только здесь.
     Сервера у панели нет, и притворяться, что он есть, нечестно. */
  var KEYS = {
    account: "signal.account", marks: "signal.marks", dues: "signal.dues",
    imported: "signal.imported", token: "signal.token"
  };

  function readStore(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) {
      return fallback;
    }
  }

  function writeStore(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (e) {
      return false;
    }
  }

  function dropStore(key) {
    try { window.localStorage.removeItem(key); } catch (e) { /* приватный режим */ }
  }

  /* ---- сборка данных из трёх источников -------------------------------- */

  var inbox = window.SIGNAL_INBOX || { visits: [], requests: [] };
  var imported = readStore(KEYS.imported, { visits: [], requests: [] });
  var marks = readStore(KEYS.marks, {});
  var dues = readStore(KEYS.dues, {});

  var visits = [];
  var applications = [];
  var byId = {};
  var applicationByVisit = {};
  var applicationById = {};

  function rebuild() {
    var seen = {};
    visits = [];
    applications = [];
    byId = {};
    applicationByVisit = {};
    applicationById = {};

    [D.visits, inbox.visits, imported.visits].forEach(function (list) {
      (list || []).forEach(function (visit) {
        if (seen[visit.visit_id]) return;
        seen[visit.visit_id] = true;
        visits.push(visit);
        byId[visit.visit_id] = visit;
      });
    });

    var seenRequests = {};
    [window.SIGNAL_APPLICATIONS, inbox.requests, imported.requests].forEach(function (list) {
      (list || []).forEach(function (request) {
        var id = request.request_id || request.visit_id;
        if (seenRequests[id]) return;
        seenRequests[id] = true;
        applications.push(request);
        applicationById[id] = request;
        applicationByVisit[request.visit_id] = request;
      });
    });
  }

  rebuild();

  var accounts = accountsApi.list(D.villages);
  var account = accountsApi.find(accounts, readStore(KEYS.account, accountsApi.MANAGER_ID));

  var availableDates = dateRange.bounds(visits);
  var state = {
    dateFrom: availableDates.min, dateTo: availableDates.max,
    preset: "all", village: "", manager: "", bucket: "", applicationKind: ""
  };

  /* ---- подготовка управления ------------------------------------------ */

  function metaLine() {
    var loaded = visits.length - D.visits.length;
    var text = D.totals.visits + " учебных консультаций · " +
      D.villages.length + " посёлка · разбор от " + D.generated_at.slice(0, 10);
    if (loaded > 0) text += " · загружено после: " + loaded;
    return text;
  }

  $("meta").textContent = metaLine();

  $("account").innerHTML = accounts.map(function (item) {
    return '<option value="' + esc(item.id) + '">' + esc(item.label) + "</option>";
  }).join("");
  $("account").value = account.id;

  D.villages.forEach(function (v) {
    $("village").insertAdjacentHTML("beforeend",
      '<option value="' + esc(v.name) + '">' + esc(v.name) + "</option>");
  });
  D.managers.forEach(function (m) {
    $("manager").insertAdjacentHTML("beforeend",
      '<option value="' + esc(m.name) + '">' + esc(m.name) + "</option>");
  });

  /* Точка не выбирает посёлок: её посёлок один, и подменить его нельзя. */
  function syncAccount() {
    var scope = accountsApi.scope(account);
    $("account-hint").textContent = account.hint;
    $("village").value = scope;
    $("village").disabled = !!scope;
    $("oversight").hidden = !accountsApi.isManager(account);
    document.body.classList.toggle("is-manager", accountsApi.isManager(account));
  }

  function syncDateInputs() {
    [$("date-from"), $("date-to")].forEach(function (input) {
      input.min = availableDates.min;
      input.max = availableDates.max;
    });
    $("date-from").value = state.dateFrom;
    $("date-to").value = state.dateTo;
    [].forEach.call($("range-presets").children, function (button) {
      var active = button.dataset.rangePreset === state.preset;
      button.classList.toggle("on", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  /* ---- выборка -------------------------------------------------------- */

  function currentVisits() {
    return accountsApi.filter(account, visits).filter(function (v) {
      return dateRange.includes(v.date, state.dateFrom, state.dateTo) &&
        (!state.village || v.village === state.village) &&
        (!state.manager || v.manager === state.manager);
    });
  }

  function currentApplications() {
    return accountsApi.filter(account, applications).filter(function (item) {
      return dateRange.includes(item.date, state.dateFrom, state.dateTo) &&
        (!state.village || item.village === state.village) &&
        (!state.manager || item.manager === state.manager);
    });
  }

  function countBuckets(rows) {
    var c = {};
    rows.forEach(function (v) { if (v.bucket) c[v.bucket] = (c[v.bucket] || 0) + 1; });
    return c;
  }

  /* ---- отрисовка обзора ----------------------------------------------- */

  function renderTiles(rows, counts) {
    var analyzed = rows.filter(function (v) { return v.analyzed; });
    var business = analyzed.filter(function (v) { return v.bucket !== "noise"; });
    var sold = counts.sold || 0, failed = counts.failed || 0;
    var worse = analyzed.filter(function (v) { return v.mood && v.mood.trend === "worsened"; }).length;
    var waiting = rows.length - analyzed.length;
    var tiles = [
      [rows.length, "визитов", false,
        "Все разговоры за выбранный период, включая тех, кто зашёл поговорить."],
      [business.length ? Math.round(100 * sold / business.length) + "%" : "—", "конверсия в заявку", false,
        "Доля деловых визитов, где услуга оформлена. Болтовня в знаменатель не идёт."],
      [failed, "обращений потеряно", failed > 0,
        "Человек пришёл с делом и ушёл ни с чем: заявка не оформлена или оформлена так, что мастера по ней не отправить."],
      [business.length ? Math.round(100 * failed / business.length) + "%" : "—", "доля потерь", failed > 0,
        "Потерянные обращения к числу деловых визитов."],
      [worse, "ушли хуже, чем пришли", false,
        "Агент сравнивает настроение посетителя в начале и в конце разговора. Здесь — сколько ушли раздражённее, чем зашли."],
      [waiting ? waiting : (counts.noise || 0), waiting ? "ждут разбора" : "зашли не по делу", false,
        waiting ? "Загруженные расшифровки, которые агент ещё не разбирал."
                : "Зашли поговорить или вообще не разговор с посетителем."]
    ];
    $("tiles").innerHTML = tiles.map(function (t) {
      return '<div class="tile' + (t[2] ? " alarm" : "") + '" title="' + esc(t[3] || "") +
        '"><b>' + esc(t[0]) + "</b><span>" + esc(t[1]) + "</span></div>";
    }).join("");
  }

  function renderDonut(counts) {
    var order = D.buckets_meta.map(function (b) { return b.key; });
    var total = order.reduce(function (s, k) { return s + (counts[k] || 0); }, 0);
    var R = 46, C = 2 * Math.PI * R, off = 0;
    var svg = ['<circle cx="60" cy="60" r="' + R + '" fill="none" stroke="#eef0f3" stroke-width="16"/>'];
    order.forEach(function (k) {
      var n = counts[k] || 0;
      if (!n) return;
      var len = C * n / total;
      svg.push('<circle cx="60" cy="60" r="' + R + '" fill="none" stroke="' + COLORS[k] +
        '" stroke-width="16" stroke-dasharray="' + len.toFixed(2) + " " + (C - len).toFixed(2) +
        '" stroke-dashoffset="' + (-off).toFixed(2) + '" transform="rotate(-90 60 60)"/>');
      off += len;
    });
    var lost = counts.failed || 0;
    svg.push('<text class="hole-num" x="60" y="58" text-anchor="middle">' +
      (total ? Math.round(100 * lost / total) : 0) + "%</text>");
    svg.push('<text class="hole-cap" x="60" y="70" text-anchor="middle">потеряно</text>');
    $("donut").innerHTML = svg.join("");

    $("legend").innerHTML = D.buckets_meta.map(function (b) {
      var n = counts[b.key] || 0;
      return '<li title="' + esc(b.hint) + '"><i class="dot" style="background:' + COLORS[b.key] +
        '"></i><span class="nm">' + esc(b.label) + '</span><span class="vl">' + n +
        '</span><span class="pc">' + (total ? Math.round(100 * n / total) : 0) + "%</span></li>";
    }).join("");
  }

  function renderWeekdays(rows) {
    // Столбец — вся активность дня недели относительно самого загруженного
    // дня, тёмная часть — визиты по делу. Доля оформленных заявок здесь стояла
    // раньше, но в понедельник она нулевая, и график выглядел сломанным.
    var by = {};
    rows.forEach(function (v) {
      var d = by[v.weekday] || (by[v.weekday] = { n: 0, biz: 0, label: v.weekday_label });
      d.n++;
      if (v.bucket !== "noise") d.biz++;
    });
    var names = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"];
    var max = 1;
    for (var k in by) max = Math.max(max, by[k].n);
    $("weekdays").innerHTML = names.map(function (nm, i) {
      var d = by[i] || { n: 0, biz: 0 };
      var h = Math.round(100 * d.n / max);
      var f = d.n ? Math.round(100 * d.biz / d.n) : 0;
      return '<div class="bar" title="' + nm + ": " + d.n + " визитов, из них " +
        d.biz + ' по делу">' +
        '<div class="val">' + (d.n || "") + "</div>" +
        '<div class="stack" style="height:' + h + '%">' +
        '<i class="fill" style="height:' + f + '%"></i></div>' +
        '<div class="cap">' + nm + "</div></div>";
    }).join("");
  }

  function renderVillages(rows) {
    var by = {};
    rows.forEach(function (v) {
      var g = by[v.village] || (by[v.village] = { n: 0, c: {} });
      g.n++;
      if (v.bucket) g.c[v.bucket] = (g.c[v.bucket] || 0) + 1;
    });
    var order = D.buckets_meta.map(function (b) { return b.key; });
    $("villages").innerHTML = Object.keys(by).sort().map(function (name) {
      var g = by[name];
      var business = g.n - (g.c.noise || 0);
      var stack = order.map(function (k) {
        var n = g.c[k] || 0;
        return n ? '<i style="width:' + (100 * n / g.n) + "%;background:" + COLORS[k] + '"></i>' : "";
      }).join("");
      function row(label, val, bad) {
        return '<div class="vrow' + (bad ? " bad" : "") + '"><span>' + label + "</span><b>" + val + "</b></div>";
      }
      return '<div class="vil"><h3>' + esc(name) + "</h3>" +
        '<div class="sub">' + g.n + " визитов</div>" +
        '<div class="vstack">' + stack + "</div>" +
        row("Оформлено заявок", g.c.sold || 0) +
        row("Обращений отработано", (g.c.handled || 0) + (g.c.clean || 0)) +
        row("Обращений потеряно", g.c.failed || 0, (g.c.failed || 0) > 0) +
        row("Конверсия", business ? Math.round(100 * (g.c.sold || 0) / business) + "%" : "—") +
        "</div>";
    }).join("");
  }

  function renderChips(counts) {
    var total = Object.keys(counts).reduce(function (s, k) { return s + counts[k]; }, 0);
    $("bucketchips").innerHTML =
      '<button class="chip' + (state.bucket ? "" : " on") + '" data-b="">Все <span class="n">' +
      total + "</span></button>" +
      D.buckets_meta.filter(function (b) { return counts[b.key]; }).map(function (b) {
        return '<button class="chip' + (state.bucket === b.key ? " on" : "") +
          '" data-b="' + b.key + '" title="' + esc(b.hint) + '">' + esc(b.label) +
          ' <span class="n">' + counts[b.key] + "</span></button>";
      }).join("");
  }

  function moodCell(v) {
    if (!v.mood) return '<span class="mood-flat">—</span>';
    var cls = v.mood.trend === "improved" ? "mood-up" : v.mood.trend === "worsened" ? "mood-down" : "mood-flat";
    var arrow = v.mood.trend === "improved" ? "↑" : v.mood.trend === "worsened" ? "↓" : "→";
    return '<span class="' + cls + '">' + arrow + " " + esc(v.mood_label) + "</span>";
  }

  function renderTable(rows, claimed) {
    var shown = rows.filter(function (v) { return !state.bucket || v.bucket === state.bucket; });
    shown.sort(visitOrder.newestFirst);
    $("rowcount").textContent = shown.length + " из " + rows.length;
    /* Пустая выборка встречается часто: день с двумя визитами плюс фильтр по
       посёлку дают ноль строк. Молча пустая таблица выглядит как поломка. */
    if (!shown.length) {
      $("rows").innerHTML = '<tr><td colspan="8" class="empty">' +
        "Под эти условия не попал ни один визит. Снимите фильтр или расширьте " +
        "диапазон дат.</td></tr>";
      return;
    }
    $("rows").innerHTML = shown.map(function (v) {
      var b = v.bucket ? BUCKET[v.bucket] : null;
      var mark = claimed[v.visit_id]
        ? ' <span class="flag" title="Человек вернулся по заявке от ' +
          esc(claimed[v.visit_id].earlier_date) + '">повторно</span>' : "";
      var type = v.analyzed
        ? esc(v.visit_type_label || "—")
        : '<span class="muted">ждёт разбора</span>';
      return '<tr data-id="' + esc(v.visit_id) + '">' +
        "<td>" + esc(v.date_label) + "</td><td>" + esc(v.started_at) + "</td>" +
        "<td>" + esc(v.village.replace("СНТ ", "")) + "</td><td>" + esc(v.manager) + "</td>" +
        "<td>" + type + mark + "</td>" +
        "<td>" + (b ? '<span class="tag" style="background:' + COLORS[v.bucket] + '">' +
          esc(b.label) + "</span>" : "—") + "</td>" +
        "<td>" + moodCell(v) + "</td>" +
        '<td class="num">' + (v.analyzed ? v.gaps.length : "—") + "</td></tr>";
    }).join("");
  }

  /* ---- косяки в кабинете менеджера ------------------------------------ */

  function renderOversight(rows, requests) {
    if (!accountsApi.isManager(account)) return;
    var issues = followups.issues(rows, requests, marks, TODAY);
    $("oversight-count").textContent = issues.length;
    if (!issues.length) {
      $("oversight-list").innerHTML =
        '<p class="hint">За выбранный период ничего не просрочено и никто не вернулся повторно.</p>';
      return;
    }

    var kinds = { claim_after_close: 0, no_request: 0, overdue: 0 };
    issues.forEach(function (issue) { kinds[issue.kind]++; });
    var summary = [];
    if (kinds.claim_after_close) summary.push(kinds.claim_after_close + " вернулись повторно");
    if (kinds.no_request) summary.push(kinds.no_request + " просили мастера без заявки");
    if (kinds.overdue) summary.push(kinds.overdue + " просрочено");

    /* Показываем пятнадцать верхних: список нужен, чтобы начать разгребать,
       а не чтобы прокрутить двести строк. Счётчик в заголовке честный. */
    var LIMIT = 15;
    var shown = issues.slice(0, LIMIT);
    $("oversight-list").innerHTML =
      '<p class="issue-summary">' + esc(summary.join(" · ")) + "</p>" +
      shown.map(function (issue) {
        return '<div class="issue issue-' + esc(issue.kind) + '" data-id="' +
          esc(issue.visit_id) + '">' +
          '<b>' + esc(issue.title) + "</b>" +
          '<span class="issue-where">' + esc(accountsApi.shortName(issue.village)) + "</span>" +
          "<p>" + esc(issue.detail) + "</p></div>";
      }).join("") +
      (issues.length > LIMIT
        ? '<p class="hint">…и ещё ' + (issues.length - LIMIT) +
          ". Сузьте период, чтобы разобрать по частям.</p>"
        : "");
  }

  /* ---- заявки ---------------------------------------------------------- */

  var KIND_LABELS = {
    connection: "Подключение", service: "Выезд мастера", setup: "Настройка",
    callback: "Перезвонить", billing: "Списания", retention: "Отключение",
    referral: "Рекомендация"
  };

  /* Что ещё уместно предложить по этой заявке. Цены из каталога skynet.ru,
     который лежит в data/catalog — выдумывать их нельзя. */
  var EXTRAS = {
    service: [
      "Абонемент на 90 дней — 1600 ₽/мес вместо 2800 ₽: человек и так зимует здесь",
      "Mesh CUDY M3000 — 4500 ₽ за точку, если жалуется на дальние комнаты",
      "Антивирусная защита — 119 ₽/мес"
    ],
    setup: [
      "Организация Wi-Fi-зоны — расчёт по выезду инженера",
      "Mesh-роутеры TP-Link Deco M4, 3 шт. — 16 000 ₽",
      "Абонемент на 90 дней — 1600 ₽/мес"
    ],
    connection: [
      "Абонемент на 180 дней — 1500 ₽/мес и подключение за 1000 ₽ вместо 3000 ₽",
      "Тариф «Медиа» — 250 ₽/мес, 70 каналов",
      "Роутер Cudy WR3000, Wi-Fi 6 — 3500 ₽"
    ],
    billing: [
      "Абонемент на 90 дней — 1600 ₽/мес: снимает вопрос зимних списаний",
      "Напомнить про смс за три дня до окончания абонемента"
    ],
    retention: [
      "Абонемент на 90 дней — 1600 ₽/мес вместо базовых 2800 ₽",
      "Проверить, не закрыта ли прошлая заявка без выезда"
    ],
    callback: [
      "Перезвонить до конца срока и назвать номер обращения",
      "Абонемент на 90 дней — 1600 ₽/мес"
    ],
    referral: [
      "Начислить бонус рекомендателю",
      "Абонемент на 180 дней — 1500 ₽/мес для нового абонента"
    ]
  };

  /* Живой работой считаем заявки последних тридцати дней. У учебных смен
     июня-августа закрытие в системе никто не отслеживал, и называть их все
     просроченными — выдумка: там показываем статус, каким он был в разговоре. */
  var FRESH_DAYS = 30;

  /* Срок берём в таком порядке: поставленный менеджером руками, затем
     названный вслух в разговоре, и только потом регламентные два рабочих дня. */
  function requestState(request) {
    var id = request.request_id || request.visit_id;
    var done = followups.isDone(request, marks);
    var promised = followups.promisedDate(request.promise, request.date);
    var regulation = followups.dueDate(request.date);
    var manual = dues[id] || "";
    var due = manual || promised || regulation;
    var age = followups.daysBetween(request.date, TODAY);
    var live = age !== null && age <= FRESH_DAYS;
    var overdue = live && !done && due < TODAY;
    return {
      id: id,
      done: done,
      live: live,
      closedAt: followups.closedAt(request, marks),
      due: due,
      dueFrom: manual ? "срок поставил менеджер"
        : promised ? "срок назван в разговоре"
        : "срок по регламенту — два рабочих дня",
      regulation: regulation,
      overdue: overdue,
      label: done ? "Выполнена"
        : !live ? (request.status_label || "Учебная смена")
        : overdue ? "Просрочена" : "В работе",
      cls: done ? "done" : !live ? "archive" : overdue ? "overdue" : "open"
    };
  }

  function renderApplicationTiles(rows) {
    var done = 0, overdue = 0, open = 0;
    rows.forEach(function (item) {
      var st = requestState(item);
      if (st.done) done++;
      else if (st.overdue) overdue++;
      else if (st.live) open++;
    });
    var count = function (kind) {
      return rows.filter(function (item) { return item.kind === kind; }).length;
    };
    var tiles = [
      [rows.length, "заявок", false, "Все заявки за выбранный период."],
      [open, "в работе", false,
        "Заявки последних тридцати дней, срок по которым ещё не вышел."],
      [overdue, "просрочено", overdue > 0,
        "Два рабочих дня по регламенту прошли, отметки о выполнении нет."],
      [done, "выполнено", false, "Закрыты в системе или отмечены оператором."],
      [count("connection"), "подключений", false, ""],
      [count("service") + count("setup"), "выездов и настроек", false, ""]
    ];
    $("application-tiles").innerHTML = tiles.map(function (tile) {
      return '<div class="tile' + (tile[2] ? " alarm" : "") + '" title="' +
        esc(tile[3]) + '"><b>' + tile[0] + '</b><span>' + tile[1] + "</span></div>";
    }).join("");
  }

  function renderApplicationChips(rows) {
    var counts = {};
    rows.forEach(function (item) { counts[item.kind] = (counts[item.kind] || 0) + 1; });
    var chips = [{ key: "", label: "Все", count: rows.length }];
    Object.keys(KIND_LABELS).forEach(function (key) {
      if (counts[key]) chips.push({ key: key, label: KIND_LABELS[key], count: counts[key] });
    });
    $("application-chips").innerHTML = chips.map(function (chip) {
      return '<button class="chip' + (state.applicationKind === chip.key ? " on" : "") +
        '" data-request-kind="' + esc(chip.key) + '">' + esc(chip.label) +
        ' <span class="n">' + chip.count + "</span></button>";
    }).join("");
  }

  /* Строка реестра. Телефон, адрес и срок — отдельные ячейки: оператор ищет их
     глазами и ставит галочку, не открывая карточку. */
  function requestRow(item, claimed) {
    var st = requestState(item);
    var claim = claimed[st.id];
    var visit = byId[item.visit_id];
    var dateLabel = (visit && visit.date_label) || item.date;
    var flag = claim
      ? ' <span class="flag" title="Закрыта ' + esc(claim.closed_at || "в системе") +
        ", человек вернулся через " + claim.days + ' дней">вернулся</span>' : "";

    return '<tr data-request="' + esc(st.id) + '"' + (claim ? ' class="row-claim"' : "") + ">" +
      '<td class="pick"><input type="checkbox" data-mark-row="' + esc(st.id) + '"' +
        (st.done ? " checked" : "") + ' aria-label="Отметить выполненной"></td>' +
      "<td>" + esc(dateLabel) + '<br><span class="muted">' + esc(item.started_at) +
        "</span></td>" +
      "<td>" + esc(item.customer_name || "—") + "</td>" +
      '<td class="phone">' + esc(item.phone || "—") + "</td>" +
      '<td class="address">' + esc(item.address || "—") + flag + "</td>" +
      "<td>" + esc(item.request) + '<br><span class="muted">' +
        esc(item.kind_label || KIND_LABELS[item.kind] || "") +
        (item.external_number ? " · № " + esc(item.external_number) : "") + "</span></td>" +
      '<td class="due"><input type="date" value="' + esc(st.due) +
        '" data-due="' + esc(st.id) + '" aria-label="Срок выполнения">' +
        '<br><span class="muted">' + esc(st.dueFrom) + "</span></td>" +
      /* Отмечена выполненной, а человек вернулся — зелёная «Выполнена» здесь
         обманывает, поэтому в реестре такая строка краснеет. */
      '<td><span class="request-status ' + (claim ? "overdue" : st.cls) + '">' +
        esc(claim ? "Выезда не было" : st.label) + "</span></td>" +
      "<td>" + esc(accountsApi.shortName(item.village)) + '<br><span class="muted">' +
        esc(item.manager) + "</span></td></tr>";
  }

  function renderApplications(rows, claimed) {
    renderApplicationTiles(rows);
    renderApplicationChips(rows);
    $("applications-tab-count").textContent = rows.length;
    var shown = rows.filter(function (item) {
      return !state.applicationKind || item.kind === state.applicationKind;
    });
    shown.sort(visitOrder.newestFirst);
    $("application-count").textContent = shown.length + " из " + rows.length;

    if (!shown.length) {
      $("application-rows").innerHTML = '<tr><td colspan="9" class="empty">' +
        "Под эти условия не попала ни одна заявка.</td></tr>";
      return;
    }

    /* Сгруппировано по посёлкам: мастер едет по посёлку, а не по датам.
       Внутри посёлка — от новых к старым. */
    var groups = {};
    shown.forEach(function (item) {
      (groups[item.village] || (groups[item.village] = [])).push(item);
    });
    $("application-rows").innerHTML = Object.keys(groups).sort().map(function (village) {
      var items = groups[village];
      /* Считаем только живые заявки: закрытые учебные смены не «висят». */
      var open = items.filter(function (item) {
        var st = requestState(item);
        return st.live && !st.done;
      }).length;
      return '<tr class="group"><td colspan="9">' + esc(accountsApi.shortName(village)) +
        ' <span class="count">' + items.length + " " +
        plural(items.length, "заявка", "заявки", "заявок") + " · " +
        (open ? "в работе " + open : "в работе нет") +
        "</span></td></tr>" +
        items.map(function (item) { return requestRow(item, claimed); }).join("");
    }).join("");
  }

  /* ---- панель: разбор визита ------------------------------------------ */

  function transcript(v, ev) {
    return "<h4>Разговор целиком</h4><div class=\"dialog\">" + v.turns.map(function (t) {
      return '<div class="turn ' + t.speaker + (ev[t.idx] !== undefined ? " ev" : "") +
        '" id="t' + t.idx + '"><span class="n">' + t.idx + '</span><span><span class="sp">' +
        esc(t.role) + ":</span> " + esc(t.text) +
        (ev[t.idx] ? ' <span class="badge">' + esc(ev[t.idx]) + "</span>" : "") +
        "</span></div>";
    }).join("") + "</div>";
  }

  function claimBanner(claim) {
    if (!claim) return "";
    return '<div class="claim-banner"><b>Это повторный приход</b>' +
      "<p>Обращение " + esc(claim.earlier_number) + " от " + esc(claim.earlier_date) +
      (claim.was_closed
        ? " закрыто " + esc(claim.closed_at) +
          (claim.closed_by ? " (" + esc(claim.closed_by) + ")" : "") + ", выезда не было."
        : " всё ещё не закрыто.") +
      " Человек вернулся через " + claim.days + " дней.</p></div>";
  }

  function openVisit(id) {
    var v = byId[id];
    if (!v) return;
    var application = applicationByVisit[id];
    var ev = {};
    function mark(list, why) {
      (list || []).forEach(function (i) { ev[i] = why; });
    }
    (v.gaps || []).forEach(function (g) { mark(g.evidence, g.name); });
    (v.refusal_reasons || []).forEach(function (r) { mark(r.evidence, r.label); });
    (v.facts || []).forEach(function (f) { mark([f.turn_idx], "факт: " + f.status); });
    if (v.break_point) mark([v.break_point.turn_idx], "точка перелома");
    if (v.overreach) mark(v.overreach.evidence, "сделано лишнее");
    if (v.mood) mark(v.mood.evidence, "настроение");
    if (application) mark(application.evidence_turns, "данные заявки");

    var html = "<h3>" + esc(v.visit_type_label || "Визит без разбора") + "</h3>" +
      '<div class="who">' + esc(v.date_label) + " · " + esc(v.weekday_label) + " · " +
      esc(v.started_at) + " · " + esc(v.village) + " · " + esc(v.manager) +
      (v.confidence && v.confidence !== "high" && v.confidence
        ? ' · <span class="badge warn">тип определён неуверенно</span>' : "") + "</div>";

    html += claimBanner(claimsByVisit[id]);

    if (application) {
      html += '<p><button type="button" class="link" data-open-request="' +
        esc(application.request_id || application.visit_id) +
        '">Открыть карточку заявки</button></p>';
    }

    if (v.analyzed) {
      html += '<p><span class="badge" style="border-color:' + COLORS[v.bucket] + ";color:" +
        COLORS[v.bucket] + '">' + esc(BUCKET[v.bucket].label) + "</span>" +
        '<span class="badge">' + esc(v.outcome_label) + "</span>" +
        (v.mood ? '<span class="badge">' + esc(v.mood_label) + " · " +
          esc(D.trend_labels[v.mood.trend]) + "</span>" : "") + "</p>";

      if (v.mood && v.mood.why) html += "<p>" + esc(v.mood.why) + "</p>";

      if (v.overreach) {
        html += "<h4>Сделано лишнего</h4><div class='finding missed'><b>" +
          esc(v.overreach.kind) + "</b>" + esc(v.overreach.why) +
          ' <span class="ev" data-go="' + v.overreach.evidence[0] + '">реплика ' +
          v.overreach.evidence.join(", ") + "</span></div>";
      }

      if (v.gaps.length) {
        html += "<h4>Точки роста (" + v.gaps.length + ")</h4>" + v.gaps.map(function (g) {
          return '<div class="finding ' + g.status + '"><b>' + esc(g.name) +
            (g.status === "missed" ? " — пропущен" : " — частично") + "</b>" +
            esc(g.comment) + (g.evidence.length
              ? ' <span class="ev" data-go="' + g.evidence[0] + '">реплика ' +
                g.evidence.join(", ") + "</span>" : "") + "</div>";
        }).join("");
      } else {
        html += "<h4>Точки роста</h4><p>Замечаний нет: весь применимый сценарий пройден.</p>";
      }

      if (v.break_point) {
        html += "<h4>Точка перелома</h4><div class='finding'>" + esc(v.break_point.why) +
          ' <span class="ev" data-go="' + v.break_point.turn_idx + '">реплика ' +
          v.break_point.turn_idx + "</span></div>";
      }

      if ((v.facts || []).length) {
        html += "<h4>Проверка фактов по каталогу</h4>" + v.facts.map(function (f) {
          return '<div class="finding' + (f.status === "wrong" ? " missed" : "") + '"><b>' +
            esc(f.claim) + "</b>" + (f.expected ? "ожидалось: " + esc(f.expected) : "") +
            ' <span class="ev" data-go="' + f.turn_idx + '">реплика ' + f.turn_idx + "</span></div>";
        }).join("");
      }
    } else {
      html += "<p>Расшифровка загружена, агент её ещё не разбирал. Разбор " +
        "запускается на машине с пайплайном, ключ GigaChat задаётся в окне импорта.</p>";
    }

    html += transcript(v, ev);

    $("panel-body").innerHTML = html;
    $("panel").hidden = false;
    $("panel").scrollTop = 0;
  }

  /* ---- панель: карточка заявки ---------------------------------------- */

  function checklistRow(ok, label, note) {
    return '<li class="' + (ok ? "yes" : "no") + '"><b>' + (ok ? "✓" : "✗") + "</b>" +
      "<span>" + esc(label) + (note ? ' <span class="muted">' + esc(note) + "</span>" : "") +
      "</span></li>";
  }

  function openRequest(id) {
    var request = applicationById[id];
    if (!request) return;
    var visit = byId[request.visit_id];
    var st = requestState(request);
    var claim = claimsByRequest[request.request_id || request.visit_id];

    var html = '<h3>' + esc(request.address || "Адрес не назван") + "</h3>" +
      '<div class="who">' + esc(request.customer_name || "Имя не названо") + " · " +
      esc((visit && visit.date_label) || request.date) + ", " + esc(request.started_at) +
      " · " + esc(request.village) + " · " + esc(request.manager) + "</div>";

    html += claimBanner(claim);

    html += '<div class="request-detail"><b>' + esc(request.request) + "</b>" +
      "<span>" + esc(request.kind_label || "") +
      (request.external_number ? " · обращение № " + esc(request.external_number) : "") +
      (request.phone ? " · " + esc(request.phone) : "") + "</span>" +
      "<span>" + esc(request.promise || "Обещание не проговорено") + "</span></div>";

    html += "<h4>Чек-лист заявки</h4><ul class=\"checklist\">" +
      checklistRow(!!request.external_number, "Номер обращения назван",
        request.external_number ? "" : "мастеру не на что сослаться") +
      checklistRow(!!request.address, "Адрес записан",
        request.address ? "" : "ехать некуда") +
      checklistRow(!!request.phone, "Телефон записан",
        request.phone ? "" : "предупредить о выезде нечем") +
      checklistRow(!!request.promise, "Срок проговорён вслух") +
      /* Галочка «выполнена» рядом с претензией — ровно та ложь, из-за которой
         всё и случилось. Если человек вернулся, отметка идёт крестиком. */
      (claim && claim.was_closed
        ? checklistRow(false, "Отмечена выполненной " + esc(st.closedAt),
            "— выезда не было, человек вернулся")
        : checklistRow(st.done, st.done ? "Выполнена " + esc(st.closedAt) : "Ещё не выполнена",
            st.overdue ? "срок вышел " + st.due : "")) +
      "</ul>";

    html += "<h4>Когда выполнять</h4>" +
      '<p class="when-row"><input type="date" value="' + esc(st.due) +
      '" data-due="' + esc(st.id) + '" aria-label="Срок выполнения">' +
      '<span class="muted">' + esc(st.dueFrom) + "</span></p>" +
      '<p class="when' + (st.overdue ? " bad" : "") + '">' +
      (st.done ? "Отмечена выполненной " + esc(st.closedAt) + "."
        : !st.live
          ? "Смена учебная и давно закрыта: срок по ней уже ни о чём не говорит."
          : st.overdue ? "Срок уже вышел." : "Срок ещё не вышел.") +
      " По регламенту на выезд два рабочих дня, это до " + esc(st.regulation) +
      ". Дату можно поправить руками.</p>";

    html += '<p><button type="button" class="action' + (st.done ? " undo" : "") +
      '" data-mark="' + esc(id) + '">' +
      (st.done ? "Снять отметку о выполнении" : "Отметить выполненной") + "</button></p>";

    var extras = EXTRAS[request.kind] || [];
    if (extras.length) {
      html += "<h4>Что ещё можно предложить</h4><ul class=\"extras\">" +
        extras.map(function (line) { return "<li>" + esc(line) + "</li>"; }).join("") +
        "</ul>";
    }

    if (visit) {
      var ev = {};
      (request.evidence_turns || []).forEach(function (i) { ev[i] = "данные заявки"; });
      (visit.gaps || []).forEach(function (g) {
        (g.evidence || []).forEach(function (i) { ev[i] = g.name; });
      });
      html += transcript(visit, ev);
    }

    $("panel-body").innerHTML = html;
    $("panel").hidden = false;
    $("panel").scrollTop = 0;
  }

  /* ---- окно импорта ---------------------------------------------------- */

  function tokenStatus() {
    var token = readStore(KEYS.token, "");
    $("token-status").textContent = token
      ? "Ключ сохранён в этом браузере · " + token.slice(0, 4) + "…" + token.slice(-4)
      : "Ключ не сохранён";
    $("token-forget").hidden = !token;
  }

  function importStatus(text, bad) {
    var box = $("import-result");
    box.textContent = text;
    box.classList.toggle("bad", !!bad);
  }

  function applyImport(text) {
    var result = importApi.parse(text);
    if (!result.ok) {
      importStatus(result.errors.join(" "), true);
      return;
    }
    var merged = importApi.merge(imported, result);
    imported = { visits: merged.visits, requests: merged.requests };
    if (!writeStore(KEYS.imported, imported)) {
      importStatus("Браузер не дал сохранить загруженное — освободите место в хранилище.", true);
      return;
    }
    rebuild();
    availableDates = dateRange.bounds(visits);
    /* Новые смены приходят с более поздними датами, чем учебные. Если показан
       весь период — расширяем его, иначе загруженное останется за кадром. */
    if (state.preset === "all") {
      state.dateFrom = availableDates.min;
      state.dateTo = availableDates.max;
    }
    $("meta").textContent = metaLine();
    syncDateInputs();
    importStatus(importApi.summary(result, merged) +
      (result.errors.length ? " · пропущено: " + result.errors.length : ""));
    draw();
  }

  function loadSample(name) {
    /* С file:// браузер не даст прочитать соседний файл, поэтому примеры
       открываются обычным выбором файла, а кнопка лишь подсказывает путь. */
    if (window.location.protocol === "file:") {
      importStatus("Откройте файл data/" + name + " кнопкой «Выбрать файл» — " +
        "со страницы, открытой как файл, браузер читать соседние файлы запрещает.", true);
      return;
    }
    var request = new XMLHttpRequest();
    request.open("GET", "data/" + name, true);
    request.onload = function () {
      if (request.status >= 200 && request.status < 400) applyImport(request.responseText);
      else importStatus("Не удалось открыть data/" + name, true);
    };
    request.onerror = function () { importStatus("Не удалось открыть data/" + name, true); };
    request.send();
  }

  /* ---- события -------------------------------------------------------- */

  var claimsByVisit = {};
  var claimsByRequest = {};

  function draw() {
    var rows = currentVisits();
    var requests = currentApplications();
    var claims = followups.claims(accountsApi.filter(account, visits),
                                  accountsApi.filter(account, applications), marks);
    claimsByVisit = followups.claimByVisit(claims);
    claimsByRequest = followups.claimByRequest(claims);

    var counts = countBuckets(rows);
    renderTiles(rows, counts);
    renderDonut(counts);
    renderWeekdays(rows);
    renderVillages(rows);
    renderChips(counts);
    renderTable(rows, claimsByVisit);
    renderApplications(requests, claimsByRequest);
    renderOversight(rows, requests);
  }

  function switchView(name) {
    var applicationsActive = name === "applications";
    $("overview-view").hidden = applicationsActive;
    $("applications-view").hidden = !applicationsActive;
    $("overview-tab").setAttribute("aria-selected", applicationsActive ? "false" : "true");
    $("applications-tab").setAttribute("aria-selected", applicationsActive ? "true" : "false");
    $("panel").hidden = true;
  }

  function updateDateRange(changed) {
    var next = dateRange.normalize(
      $("date-from").value, $("date-to").value,
      availableDates.min, availableDates.max, changed
    );
    state.dateFrom = next.start;
    state.dateTo = next.end;
    state.preset = "";
    syncDateInputs();
    draw();
  }

  $("account").addEventListener("change", function () {
    account = accountsApi.find(accounts, this.value);
    writeStore(KEYS.account, account.id);
    state.village = accountsApi.scope(account);
    $("panel").hidden = true;
    syncAccount();
    draw();
  });
  $("date-from").addEventListener("change", function () { updateDateRange("start"); });
  $("date-to").addEventListener("change", function () { updateDateRange("end"); });
  $("range-presets").addEventListener("click", function (e) {
    var button = e.target.closest("button[data-range-preset]");
    if (!button) return;
    var name = button.dataset.rangePreset;
    var next = dateRange.preset(
      availableDates.max, name, availableDates.min, availableDates.max
    );
    state.dateFrom = next.start;
    state.dateTo = next.end;
    state.preset = name;
    syncDateInputs();
    draw();
  });
  $("village").addEventListener("change", function () { state.village = this.value; draw(); });
  $("manager").addEventListener("change", function () { state.manager = this.value; draw(); });
  $("bucketchips").addEventListener("click", function (e) {
    var c = e.target.closest(".chip");
    if (!c) return;
    state.bucket = c.dataset.b;
    draw();
  });
  document.querySelector(".view-tabs").addEventListener("click", function (e) {
    var tab = e.target.closest("button[data-view]");
    if (tab) switchView(tab.dataset.view);
  });
  $("application-chips").addEventListener("click", function (e) {
    var chip = e.target.closest("button[data-request-kind]");
    if (!chip) return;
    state.applicationKind = chip.dataset.requestKind;
    draw();
  });
  $("rows").addEventListener("click", function (e) {
    var tr = e.target.closest("tr");
    if (!tr || !tr.dataset.id) return;
    [].forEach.call(this.children, function (x) { x.classList.toggle("sel", x === tr); });
    openVisit(tr.dataset.id);
  });
  /* Галочка и срок правятся прямо в реестре и карточку не открывают: оператор
     закрывает десяток заявок подряд, и каждый раз открывать панель — мучение. */
  function toggleDone(id) {
    var request = applicationById[id];
    if (!request) return;
    var done = followups.isDone(request, marks);
    marks[id] = done ? { done: false } : { done: true, at: TODAY };
    writeStore(KEYS.marks, marks);
  }

  $("application-rows").addEventListener("change", function (e) {
    var box = e.target.closest("[data-mark-row]");
    if (box) {
      toggleDone(box.dataset.markRow);
      draw();
      if (!$("panel").hidden) openRequest(box.dataset.markRow);
      return;
    }
    var due = e.target.closest("[data-due]");
    if (due) {
      var id = due.dataset.due;
      var request = applicationById[id];
      if (!request) return;
      /* Пустое поле возвращает срок к тому, что слышно в разговоре или к
         регламенту: руками поставленный срок — это именно поправка. */
      if (due.value) dues[id] = due.value;
      else delete dues[id];
      writeStore(KEYS.dues, dues);
      draw();
    }
  });

  $("application-rows").addEventListener("click", function (e) {
    if (e.target.closest("input")) return;
    var row = e.target.closest("tr[data-request]");
    if (!row) return;
    [].forEach.call(this.querySelectorAll("tr"), function (x) {
      x.classList.toggle("sel", x === row);
    });
    openRequest(row.dataset.request);
  });
  $("oversight-list").addEventListener("click", function (e) {
    var issue = e.target.closest(".issue");
    if (issue && issue.dataset.id) openVisit(issue.dataset.id);
  });
  $("panel-body").addEventListener("click", function (e) {
    var open = e.target.closest("[data-open-request]");
    if (open) { openRequest(open.dataset.openRequest); return; }

    var mark = e.target.closest("[data-mark]");
    if (mark) {
      toggleDone(mark.dataset.mark);
      draw();
      openRequest(mark.dataset.mark);
      return;
    }

    var s = e.target.closest("[data-go]");
    if (!s) return;
    var el = document.getElementById("t" + s.dataset.go);
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    el.classList.remove("flash");
    void el.offsetWidth;
    el.classList.add("flash");
  });
  $("panel-body").addEventListener("change", function (e) {
    var due = e.target.closest("[data-due]");
    if (!due) return;
    var id = due.dataset.due;
    if (!applicationById[id]) return;
    if (due.value) dues[id] = due.value;
    else delete dues[id];
    writeStore(KEYS.dues, dues);
    draw();
    openRequest(id);
  });
  $("close").addEventListener("click", function () { $("panel").hidden = true; });

  $("import-open").addEventListener("click", function () {
    $("import-modal").hidden = false;
    tokenStatus();
    importStatus("");
  });
  $("import-close").addEventListener("click", function () { $("import-modal").hidden = true; });
  $("import-modal").addEventListener("click", function (e) {
    if (e.target === this) this.hidden = true;
  });
  $("token-save").addEventListener("click", function () {
    var value = $("token").value.trim();
    if (!value) return;
    writeStore(KEYS.token, value);
    $("token").value = "";
    tokenStatus();
  });
  $("token-forget").addEventListener("click", function () {
    dropStore(KEYS.token);
    tokenStatus();
  });
  $("import-file").addEventListener("change", function () {
    var file = this.files && this.files[0];
    if (!file) return;
    var reader = new FileReader();
    reader.onload = function () { applyImport(String(reader.result)); };
    reader.onerror = function () { importStatus("Файл не прочитался.", true); };
    reader.readAsText(file, "utf-8");
    this.value = "";
  });
  $("import-paste-apply").addEventListener("click", function () {
    var text = $("import-paste").value.trim();
    if (!text) { importStatus("Поле пустое.", true); return; }
    applyImport(text);
  });
  $("import-sample-asr").addEventListener("click", function () {
    loadSample("import-sample-asr.json");
  });
  $("import-sample-analysis").addEventListener("click", function () {
    loadSample("import-sample-analysis.json");
  });
  $("import-forget").addEventListener("click", function () {
    imported = { visits: [], requests: [] };
    dropStore(KEYS.imported);
    rebuild();
    availableDates = dateRange.bounds(visits);
    state.dateFrom = availableDates.min;
    state.dateTo = availableDates.max;
    $("meta").textContent = metaLine();
    syncDateInputs();
    importStatus("Загруженное через это окно убрано. Учебные смены и inbox остались.");
    draw();
  });

  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    if (!$("import-modal").hidden) $("import-modal").hidden = true;
    else $("panel").hidden = true;
  });

  syncAccount();
  syncDateInputs();
  draw();
})();
