"use strict";

// 2026 圣诞 / 2027 元旦限时彩蛋：只在本地自然日窗口内生效，过期自动熄灭。
(() => {
  const CHRISTMAS_YEAR = 2026;
  const CHRISTMAS_MONTH = 11; // Date#getMonth(): 11 = December
  const CHRISTMAS_DAYS = [24, 25];
  const NEW_YEAR_EVE_YEAR = 2026;
  const NEW_YEAR_EVE_MONTH = 11;
  const NEW_YEAR_EVE_DAY = 31;
  const NEW_YEAR_DAY_YEAR = 2027;
  const NEW_YEAR_DAY_MONTH = 0; // Date#getMonth(): 0 = January
  const NEW_YEAR_DAY_DAY = 1;
  const HOLIDAY_ATTRIBUTE = "data-budian-holiday";
  const HOLIDAY_CHRISTMAS = "christmas";
  const HOLIDAY_NEW_YEAR = "newyear";
  const HOLIDAY_EVENT = "budian:holiday";

  function toDate(value) {
    let date;
    if (value == null) date = new Date();
    else if (Object.prototype.toString.call(value) === "[object Date]") date = value;
    else date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function isChristmas(value) {
    const date = toDate(value);
    if (!date) return false;
    return (
      date.getFullYear() === CHRISTMAS_YEAR &&
      date.getMonth() === CHRISTMAS_MONTH &&
      CHRISTMAS_DAYS.includes(date.getDate())
    );
  }

  function isNewYear(value) {
    const date = toDate(value);
    if (!date) return false;
    const year = date.getFullYear();
    const month = date.getMonth();
    const day = date.getDate();
    return (
      (year === NEW_YEAR_EVE_YEAR && month === NEW_YEAR_EVE_MONTH && day === NEW_YEAR_EVE_DAY) ||
      (year === NEW_YEAR_DAY_YEAR && month === NEW_YEAR_DAY_MONTH && day === NEW_YEAR_DAY_DAY)
    );
  }

  function holidayFor(value) {
    if (isChristmas(value)) return HOLIDAY_CHRISTMAS;
    if (isNewYear(value)) return HOLIDAY_NEW_YEAR;
    return "";
  }

  function active() {
    const value = document.documentElement.getAttribute(HOLIDAY_ATTRIBUTE);
    return value === HOLIDAY_CHRISTMAS || value === HOLIDAY_NEW_YEAR;
  }

  function sync(value) {
    const next = holidayFor(value);
    const root = document.documentElement;
    const was = root.getAttribute(HOLIDAY_ATTRIBUTE) || "";
    if (next) root.setAttribute(HOLIDAY_ATTRIBUTE, next);
    else root.removeAttribute(HOLIDAY_ATTRIBUTE);
    if (next !== was) {
      try {
        document.dispatchEvent(new CustomEvent(HOLIDAY_EVENT, {
          detail: { active: !!next, holiday: next || null },
        }));
      } catch (_) { /* 事件失败不影响彩蛋显示 */ }
    }
    return !!next;
  }

  window.budianHoliday = { isChristmas, isNewYear, sync, active };
  sync();
  window.setInterval(() => {
    // 页面跨过午夜时，在圣诞（12/24–12/25）、元旦（12/31–1/1）与平日之间自动切换。
    sync();
  }, 30000);
})();
