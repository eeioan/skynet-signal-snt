/* Чистые функции диапазона дат. Подключаются в браузере как SIGNAL_DATE_RANGE
   и импортируются Node-тестами без DOM и сборки. */

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.SIGNAL_DATE_RANGE = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function isDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value || "")) return false;
    var parts = value.split("-").map(Number);
    var date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    return date.getUTCFullYear() === parts[0] &&
      date.getUTCMonth() === parts[1] - 1 && date.getUTCDate() === parts[2];
  }

  function bounds(visits) {
    var dates = (visits || []).map(function (visit) { return visit.date; }).filter(isDate).sort();
    return dates.length ? { min: dates[0], max: dates[dates.length - 1] } : { min: "", max: "" };
  }

  function clamp(value, min, max) {
    if (!isDate(value)) return "";
    if (min && value < min) return min;
    if (max && value > max) return max;
    return value;
  }

  function normalize(start, end, min, max, changed) {
    start = clamp(start, min, max) || min;
    end = clamp(end, min, max) || max;
    if (start && end && start > end) {
      if (changed === "start") end = start;
      else start = end;
    }
    return { start: start, end: end };
  }

  function addDays(value, amount) {
    if (!isDate(value)) return "";
    var parts = value.split("-").map(Number);
    var date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] + amount));
    return date.toISOString().slice(0, 10);
  }

  function preset(anchor, name, min, max) {
    anchor = clamp(anchor, min, max) || max || min;
    if (!anchor) return { start: "", end: "" };
    if (name === "all") return { start: min, end: max };
    if (name === "yesterday") {
      var yesterday = clamp(addDays(anchor, -1), min, max);
      return { start: yesterday, end: yesterday };
    }
    var days = { week: 7, fortnight: 14, month: 30 }[name];
    if (!days) return { start: min, end: max };
    return normalize(addDays(anchor, -(days - 1)), anchor, min, max, "start");
  }

  function includes(value, start, end) {
    return isDate(value) && (!start || value >= start) && (!end || value <= end);
  }

  return {
    isDate: isDate, bounds: bounds, normalize: normalize,
    addDays: addDays, preset: preset, includes: includes
  };
});
