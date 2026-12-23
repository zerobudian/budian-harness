"use strict";

// 2026 圣诞限时彩蛋：只在这两个本地自然日生效，过期自动熄灭。
(() => {
  const CHRISTMAS_YEAR = 2026;
  const CHRISTMAS_MONTH = 11; // Date#getMonth(): 11 = December
  const CHRISTMAS_DAYS = [24, 25];
  const HOLIDAY_ATTRIBUTE = "data-budian-holiday";
  const HOLIDAY_VALUE = "christmas";
  const HOLIDAY_EVENT = "budian:holiday";

  function isChristmas(value) {
    let date;
    if (value == null) date = new Date();
    else if (Object.prototype.toString.call(value) === "[object Date]") date = value;
    else date = new Date(value);
    if (Number.isNaN(date.getTime())) return false;
    return (
      date.getFullYear() === CHRISTMAS_YEAR &&
      date.getMonth() === CHRISTMAS_MONTH &&
      CHRISTMAS_DAYS.includes(date.getDate())
    );
  }

  function active() {
    return document.documentElement.getAttribute(HOLIDAY_ATTRIBUTE) === HOLIDAY_VALUE;
  }

  function sync(value) {
    const on = isChristmas(value);
    const root = document.documentElement;
    const was = root.getAttribute(HOLIDAY_ATTRIBUTE) === HOLIDAY_VALUE;
    if (on) root.setAttribute(HOLIDAY_ATTRIBUTE, HOLIDAY_VALUE);
    else root.removeAttribute(HOLIDAY_ATTRIBUTE);
    if (on !== was) {
      try {
        document.dispatchEvent(new CustomEvent(HOLIDAY_EVENT, { detail: { active: on } }));
      } catch (_) { /* 事件失败不影响彩蛋显示 */ }
    }
    return on;
  }

  window.budianHoliday = { isChristmas, sync, active };
  sync();
  window.setInterval(() => {
    // 页面跨过午夜时，在 12/24、12/25 与其他日期之间自动切换。
    sync();
  }, 30000);
})();
