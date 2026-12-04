/* Порядок визитов в таблице. Подключается в браузере как SIGNAL_VISIT_ORDER
   и импортируется Node-тестами без DOM и сборки. */

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.SIGNAL_VISIT_ORDER = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function newestFirst(a, b) {
    var aKey = (a.date || "") + "T" + (a.started_at || "");
    var bKey = (b.date || "") + "T" + (b.started_at || "");
    if (aKey === bKey) return 0;
    return aKey < bKey ? 1 : -1;
  }

  return { newestFirst: newestFirst };
});
