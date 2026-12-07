/* Что стало с заявкой после того, как человек ушёл из вагончика.

   Главный случай, ради которого всё это писалось: заявку закрыли в системе,
   мастер не выехал, и через неделю человек возвращается с претензией. По
   отдельности оба разговора выглядят нормально — связь между ними видна
   только если сопоставить их по телефону и адресу.

   Подключается в браузере как SIGNAL_FOLLOWUPS и импортируется Node-тестами. */

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.SIGNAL_FOLLOWUPS = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  /* Типы визитов, с которыми человек приходит во второй раз. */
  var CLAIM_TYPES = {
    complaint_no_show: true,
    complaint_no_master: true,
    complaint_works_badly: true,
    cancel_threat: true
  };

  /* Регламент выезда — два рабочих дня. Отсюда считается срок. */
  var WORKDAYS = 2;

  function digits(value) {
    return String(value || "").replace(/\D/g, "");
  }

  /* Телефон приводим к десяти цифрам: +7 911 ... и 8 911 ... это один номер. */
  function phoneKey(value) {
    var only = digits(value);
    if (only.length > 10) only = only.slice(-10);
    return only.length === 10 ? only : "";
  }

  /* Адрес в учебных данных пишут по-разному: «Улица Садовая, дом 14»,
     «Садовая, д. 14», «садовая 14», «Луговая, 8-й участок». Выкидываем слова
     «улица», «дом», «участок» и пунктуацию — остаются улица и номер.
     Словарь, а не регулярка с \b: в JavaScript граница слова кириллицу не
     видит, и «дом» такой регуляркой не вычёркивается. */
  var ADDRESS_STOP = {
    "улица": 1, "ул": 1, "дом": 1, "д": 1, "участок": 1, "уч": 1, "й": 1
  };

  function addressKey(value) {
    return String(value || "")
      .toLowerCase()
      .replace(/ё/g, "е")
      .replace(/[^a-zа-я0-9]+/g, " ")
      .split(" ")
      .filter(function (word) { return word && !ADDRESS_STOP[word]; })
      .join(" ");
  }

  function keysOf(record) {
    var keys = [];
    var phone = phoneKey(record && record.phone);
    if (phone) keys.push("phone:" + phone);
    var address = addressKey(record && record.address);
    if (address) keys.push("address:" + ((record && record.village) || "") + "|" + address);
    var number = String((record && record.external_number) || "");
    if (number) keys.push("number:" + number);
    ((record && record.numbers) || []).forEach(function (value) {
      keys.push("number:" + value);
    });
    return keys;
  }

  /* Адрес и телефон визита берём из его же заявки, а если заявки нет —
     вытаскиваем из реплик: именно такие визиты и есть потерянные обращения. */
  var PHONE_RE = /(?:\+7|8)[\s(.-]*\d{3}[\s).-]*\d{3}[\s.-]*\d{2}[\s.-]*\d{2}/;
  var ADDRESS_RE = /((?:улица\s+)?[А-ЯЁ][а-яё]+\s*,?\s*(?:(?:дом|участок)\s*\d+|\d+-й\s+участок|\d+))/;
  /* Номер обращения: четыре-восемь цифр подряд, не кусок телефона. */
  var NUMBER_RE = /(?:^|[^\d+()\-])(\d{4,8})(?![\d-])/g;

  function contactsOf(visit, request) {
    var phone = request ? (request.phone || "") : "";
    var address = request ? (request.address || "") : "";
    var numbers = [];
    /* Реплики читаем всегда, даже когда заявка есть: в претензии человек почти
       всегда называет номер прошлого обращения («5104, я записал»), и это
       самая надёжная ниточка к предыдущему разговору. */
    ((visit && visit.turns) || []).forEach(function (turn) {
      var text = turn.text || "";
      if (!phone) {
        var m = PHONE_RE.exec(text);
        if (m) phone = m[0];
      }
      if (!address) {
        var a = ADDRESS_RE.exec(text);
        if (a) address = a[1];
      }
      var found;
      NUMBER_RE.lastIndex = 0;
      while ((found = NUMBER_RE.exec(text)) !== null) numbers.push(found[1]);
    });
    return {
      phone: phone,
      address: address,
      numbers: numbers,
      village: visit ? visit.village : (request ? request.village : "")
    };
  }

  function addDays(date, days) {
    var parts = String(date || "").split("-").map(Number);
    var value = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    value.setUTCDate(value.getUTCDate() + days);
    return value.toISOString().slice(0, 10);
  }

  function daysBetween(from, to) {
    var a = Date.parse(from + "T00:00:00Z");
    var b = Date.parse(to + "T00:00:00Z");
    if (isNaN(a) || isNaN(b)) return null;
    return Math.round((b - a) / 86400000);
  }

  /* Срок выезда: два рабочих дня, выходные не считаются. */
  function dueDate(date, workdays) {
    var left = workdays === undefined ? WORKDAYS : workdays;
    var value = date;
    while (left > 0) {
      value = addDays(value, 1);
      var weekday = new Date(value + "T00:00:00Z").getUTCDay();
      if (weekday !== 0 && weekday !== 6) left--;
    }
    return value;
  }

  /* Срок, названный вслух. Менеджеры говорят датами словами — «мастер до
     второго декабря», «монтаж до одиннадцатого декабря» — и такими же словами
     обещают «завтра с утра». Это и есть срок из разговора; если его нет,
     остаётся регламент. */
  var ORDINALS = [
    "первого", "второго", "третьего", "четвёртого", "пятого", "шестого",
    "седьмого", "восьмого", "девятого", "десятого", "одиннадцатого",
    "двенадцатого", "тринадцатого", "четырнадцатого", "пятнадцатого",
    "шестнадцатого", "семнадцатого", "восемнадцатого", "девятнадцатого",
    "двадцатого", "двадцать первого", "двадцать второго", "двадцать третьего",
    "двадцать четвёртого", "двадцать пятого", "двадцать шестого",
    "двадцать седьмого", "двадцать восьмого", "двадцать девятого",
    "тридцатого", "тридцать первого"
  ];
  var MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
                "августа", "сентября", "октября", "ноября", "декабря"];

  function pad(value) { return (value < 10 ? "0" : "") + value; }

  function promisedDate(text, baseDate) {
    var source = String(text || "").toLowerCase().replace(/ё/g, "ё");
    if (!source) return "";

    var iso = /(\d{4}-\d{2}-\d{2})/.exec(source);
    if (iso) return iso[1];

    var year = Number(String(baseDate || "").slice(0, 4)) || new Date().getUTCFullYear();
    for (var month = 0; month < MONTHS.length; month++) {
      if (source.indexOf(MONTHS[month]) === -1) continue;
      for (var day = ORDINALS.length - 1; day >= 0; day--) {
        if (source.indexOf(ORDINALS[day]) === -1) continue;
        var value = year + "-" + pad(month + 1) + "-" + pad(day + 1);
        /* Обещание не может быть раньше самого разговора: если получилось
           раньше, значит речь про следующий год. */
        if (baseDate && value < baseDate) value = (year + 1) + "-" + pad(month + 1) + "-" + pad(day + 1);
        return value;
      }
      var digits = new RegExp("(\\d{1,2})\\s+" + MONTHS[month]).exec(source);
      if (digits) return year + "-" + pad(month + 1) + "-" + pad(Number(digits[1]));
    }

    if (baseDate && /завтра/.test(source)) return addDays(baseDate, 1);
    if (baseDate && /сегодня/.test(source)) return baseDate;
    return "";
  }

  /* Закрыта ли заявка: либо монтажники отметили в системе, либо оператор
     отметил её в панели. Второе хранится в браузере. */
  function closedAt(request, marks) {
    var mark = marks && marks[request.request_id];
    if (mark && mark.done) return mark.at || request.closed_at || "";
    if (mark && mark.done === false) return "";
    return request.closed_at || "";
  }

  function isDone(request, marks) {
    return !!closedAt(request, marks);
  }

  /* Связываем поздний визит-претензию с ранней заявкой того же человека. */
  function claims(visits, requests, marks) {
    var byKey = {};
    (requests || []).forEach(function (request) {
      keysOf(request).forEach(function (key) {
        (byKey[key] || (byKey[key] = [])).push(request);
      });
    });

    var found = [];
    (visits || []).forEach(function (visit) {
      if (!CLAIM_TYPES[visit.visit_type]) return;
      var own = null;
      (requests || []).forEach(function (request) {
        if (request.visit_id === visit.visit_id) own = request;
      });
      var contacts = contactsOf(visit, own);
      var seen = {};
      var earlier = null;
      keysOf(contacts).forEach(function (key) {
        (byKey[key] || []).forEach(function (request) {
          if (request.visit_id === visit.visit_id) return;
          if (request.date >= visit.date) return;
          if (seen[request.request_id]) return;
          seen[request.request_id] = true;
          if (!earlier || request.date > earlier.date) earlier = request;
        });
      });
      if (!earlier) return;
      found.push({
        visit_id: visit.visit_id,
        request_id: earlier.request_id,
        village: visit.village,
        days: daysBetween(earlier.date, visit.date),
        closed_at: closedAt(earlier, marks),
        closed_by: earlier.closed_by || "",
        was_closed: isDone(earlier, marks),
        customer: earlier.customer_name,
        address: earlier.address,
        earlier_date: earlier.date,
        earlier_number: earlier.external_number,
        claim_date: visit.date,
        bucket: visit.bucket
      });
    });
    return found;
  }

  function claimByVisit(list) {
    var map = {};
    (list || []).forEach(function (claim) { map[claim.visit_id] = claim; });
    return map;
  }

  function claimByRequest(list) {
    var map = {};
    (list || []).forEach(function (claim) { map[claim.request_id] = claim; });
    return map;
  }

  /* Сколько дней заявка считается живой работой. Учебные смены закончились в
     августе, и без этого окна каждая их заявка вечно числилась бы
     просроченной — список косяков превращался бы в двести строк, по которым
     уже никуда не поедешь. */
  var FRESH_DAYS = 30;

  /* Косяки для кабинета менеджера, от самого дорогого к мелочи. */
  function issues(visits, requests, marks, today, freshDays) {
    var now = today || new Date().toISOString().slice(0, 10);
    var fresh = freshDays === undefined ? FRESH_DAYS : freshDays;
    var list = [];

    claims(visits, requests, marks).forEach(function (claim) {
      if (!claim.was_closed) return;
      list.push({
        kind: "claim_after_close",
        weight: 3,
        village: claim.village,
        visit_id: claim.visit_id,
        request_id: claim.request_id,
        title: "Заявку закрыли, мастер не приехал — человек вернулся",
        detail: claim.customer + ", " + claim.address + ". Обращение " +
          claim.earlier_number + " от " + claim.earlier_date + " закрыто " +
          claim.closed_at + ", а через " + claim.days +
          " дней человек пришёл с претензией."
      });
    });

    (visits || []).forEach(function (visit) {
      if (visit.bucket !== "failed") return;
      var missedTicket = (visit.gaps || []).some(function (gap) {
        return gap.step_id === "ticket" && gap.status === "missed";
      });
      if (!missedTicket) return;
      list.push({
        kind: "no_request",
        weight: 2,
        village: visit.village,
        visit_id: visit.visit_id,
        title: "Просили мастера — заявки нет",
        detail: visit.date_label + ", " + visit.manager +
          ". Человек прямо попросил выезд, обращение не заведено."
      });
    });

    (requests || []).forEach(function (request) {
      if (isDone(request, marks)) return;
      if (request.kind === "referral") return;
      var age = daysBetween(request.date, now);
      if (age === null || age > fresh) return;
      var due = dueDate(request.date);
      if (due >= now) return;
      list.push({
        kind: "overdue",
        weight: 1,
        village: request.village,
        visit_id: request.visit_id,
        request_id: request.request_id,
        title: "Срок вышел, заявка не закрыта",
        detail: (request.customer_name || "Имя не названо") + ", " +
          (request.address || "адрес не назван") + ". Срок был до " + due + "."
      });
    });

    list.sort(function (a, b) {
      if (a.weight !== b.weight) return b.weight - a.weight;
      return a.visit_id < b.visit_id ? 1 : -1;
    });
    return list;
  }

  return {
    CLAIM_TYPES: CLAIM_TYPES,
    phoneKey: phoneKey,
    addressKey: addressKey,
    contactsOf: contactsOf,
    dueDate: dueDate,
    promisedDate: promisedDate,
    daysBetween: daysBetween,
    closedAt: closedAt,
    isDone: isDone,
    claims: claims,
    claimByVisit: claimByVisit,
    claimByRequest: claimByRequest,
    issues: issues
  };
});
