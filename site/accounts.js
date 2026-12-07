/* Кабинеты. Точка — это вагончик в конкретном посёлке: он видит только свои
   разговоры и свои заявки. Менеджер видит все точки и вдобавок сводку косяков.
   Настоящей авторизации тут нет и не планируется в этой версии: человек просто
   выбирает кабинет из списка, как выбирают кассу в смену.

   Подключается в браузере как SIGNAL_ACCOUNTS и импортируется Node-тестами. */

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.SIGNAL_ACCOUNTS = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  var MANAGER_ID = "manager";

  function shortName(village) {
    return String(village || "").replace(/^СНТ\s+/, "");
  }

  /* Список кабинетов: сначала менеджер, потом точки по алфавиту. */
  function list(villages) {
    var names = (villages || []).map(function (item) {
      return typeof item === "string" ? item : (item && item.name) || "";
    }).filter(Boolean).sort();

    var accounts = [{
      id: MANAGER_ID,
      kind: "manager",
      village: "",
      label: "Менеджер",
      hint: "Все точки сразу, плюс отдельный список косяков"
    }];
    names.forEach(function (name) {
      accounts.push({
        id: "point:" + name,
        kind: "point",
        village: name,
        label: "Точка — " + shortName(name),
        hint: "Только разговоры и заявки этой точки"
      });
    });
    return accounts;
  }

  function find(accounts, id) {
    var list = accounts || [];
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === id) return list[i];
    }
    return list[0] || null;
  }

  /* Посёлок, которым ограничен кабинет. Пустая строка — ограничения нет. */
  function scope(account) {
    return account && account.kind === "point" ? account.village : "";
  }

  function isManager(account) {
    return !!account && account.kind === "manager";
  }

  /* Видно ли кабинету эту запись. Точка не должна случайно увидеть чужой
     посёлок: фильтр посёлка в шапке ей недоступен, и выборка режется здесь. */
  function allows(account, record) {
    var village = scope(account);
    return !village || !record || record.village === village;
  }

  function filter(account, records) {
    var village = scope(account);
    if (!village) return (records || []).slice();
    return (records || []).filter(function (record) {
      return record.village === village;
    });
  }

  return {
    MANAGER_ID: MANAGER_ID,
    list: list,
    find: find,
    scope: scope,
    isManager: isManager,
    allows: allows,
    filter: filter,
    shortName: shortName
  };
});
