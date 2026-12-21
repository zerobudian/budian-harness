"use strict";
/* i18n.js · 2026-12-05
 * BuDian Harness 前端运行时国际化（零依赖经典脚本）。
 * 默认简体中文；localStorage 'budian-lang'==='en' 时切换英文。
 * 词典由各业务脚本（app.js 等）通过 i18nRegister({...}) 注册，
 * key 为中文原文，value 为英文文案；t() 查不到时优雅回退原文。
 */
(function () {
  var LANG_KEY = "budian-lang";
  var DRAFT_KEY = "budian-draft";
  var EN_DICT = Object.create(null);

  function readStoredLang() {
    try {
      return localStorage.getItem(LANG_KEY) === "en" ? "en" : "zh";
    } catch (_) { return "zh"; }
  }

  var currentLang = readStoredLang();

  function applyDocumentLang() {
    try {
      // en 模式显式标记，让 greeting.js 等按 <html lang> 跟随；zh 保持标记默认 zh-CN。
      if (currentLang === "en") document.documentElement.lang = "en";
    } catch (_) { /* ignore */ }
  }
  applyDocumentLang();

  window.budianLang = function () { return currentLang; };

  window.i18nRegister = function (map) {
    if (!map || typeof map !== "object") return;
    for (var key in map) {
      if (!Object.prototype.hasOwnProperty.call(map, key)) continue;
      // 先注册者优先：app.js 等基础界面脚本先加载，共享中文 key 以先到的值为准，
      // 避免后加载脚本（bridge 等）覆盖已定的基础界面文案；各自的独有 key 不受影响。
      if (typeof key === "string" && typeof map[key] === "string" && !Object.prototype.hasOwnProperty.call(EN_DICT, key)) EN_DICT[key] = map[key];
    }
  };

  function substitute(text, params) {
    var out = String(text);
    if (params && typeof params === "object" && !Array.isArray(params)) {
      out = out.replace(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g, function (whole, name) {
        return Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : whole;
      });
    }
    return out;
  }

  window.t = function (str, params) {
    try {
      var raw = String(str);
      if (currentLang === "en") {
        var translated = Object.prototype.hasOwnProperty.call(EN_DICT, raw) ? EN_DICT[raw] : null;
        return substitute(translated !== null ? translated : raw, params);
      }
      return substitute(raw, params);
    } catch (_) {
      // 永不抛错：任何异常回退原始字符串。
      return String(str);
    }
  };

  window.setBudianLang = function (lang) {
    var next = lang === "en" ? "en" : "zh";
    try { localStorage.setItem(LANG_KEY, next); } catch (_) { /* ignore */ }
    try { document.documentElement.lang = next === "en" ? "en" : "zh-CN"; } catch (_) { /* ignore */ }
    // 整页 reload 前保存输入框草稿，加载后恢复，避免切换语言丢字。
    try {
      var prompt = document.getElementById("prompt");
      var draft = prompt && typeof prompt.value === "string" ? prompt.value : "";
      if (draft) sessionStorage.setItem(DRAFT_KEY, draft);
    } catch (_) { /* ignore */ }
    try {
      // 先通知当前页监听者（如 greeting.js）；随后整页刷新也会按新语言重建。
      document.dispatchEvent(new CustomEvent("budian:language", { detail: { lang: next } }));
    } catch (_) { /* ignore */ }
    location.reload();
  };

  window.__budianI18nDictSize = function () {
    var size = 0;
    for (var key in EN_DICT) {
      if (Object.prototype.hasOwnProperty.call(EN_DICT, key)) size += 1;
    }
    return size;
  };

  // 切换语言走整页 reload：静态文案在 DOMContentLoaded 一次性替换。
  function applyStaticI18n() {
    if (currentLang !== "en") return;
    var index, list, node, value;
    list = document.querySelectorAll("[data-i18n]");
    for (index = 0; index < list.length; index += 1) {
      value = list[index].getAttribute("data-i18n");
      if (value !== null) list[index].textContent = value;
    }
    list = document.querySelectorAll("[data-i18n-text]");
    for (index = 0; index < list.length; index += 1) {
      value = list[index].getAttribute("data-i18n-text");
      node = list[index].firstChild;
      while (node) {
        if (node.nodeType === 3 /* TEXT_NODE */) { node.data = value; break; }
        node = node.nextSibling;
      }
    }
    list = document.querySelectorAll("[data-i18n-placeholder]");
    for (index = 0; index < list.length; index += 1) {
      value = list[index].getAttribute("data-i18n-placeholder");
      if (value !== null) list[index].setAttribute("placeholder", value);
    }
    list = document.querySelectorAll("[data-i18n-aria]");
    for (index = 0; index < list.length; index += 1) {
      value = list[index].getAttribute("data-i18n-aria");
      if (value !== null) list[index].setAttribute("aria-label", value);
    }
    list = document.querySelectorAll("[data-i18n-title]");
    for (index = 0; index < list.length; index += 1) {
      value = list[index].getAttribute("data-i18n-title");
      if (value !== null) list[index].setAttribute("title", value);
    }
    list = document.querySelectorAll("[data-i18n-content]");
    for (index = 0; index < list.length; index += 1) {
      value = list[index].getAttribute("data-i18n-content");
      if (value !== null) list[index].setAttribute("content", value);
    }
  }

  // 对话层新增的共享文案。基础界面词典仍由 app.js 注册；这里只补 ZCode
  // conversation 自己的复制、预览与思考无障碍标签。
  window.i18nRegister({
    "复制回答": "Copy answer",
    "预览图片 {name}": "Preview image {name}",
    "关闭图片预览": "Close image preview",
    "图片加载失败": "Image failed to load"
  });

  // 加载即恢复草稿（defer 脚本在 DOMContentLoaded 前按序执行，#prompt 已存在）。
  function restoreDraft() {
    try {
      var saved = sessionStorage.getItem(DRAFT_KEY);
      if (saved === null) return;
      sessionStorage.removeItem(DRAFT_KEY);
      var prompt = document.getElementById("prompt");
      if (prompt && prompt.value === "") prompt.value = saved;
    } catch (_) { /* ignore */ }
  }
  restoreDraft();

  document.addEventListener("DOMContentLoaded", applyStaticI18n);
})();

/* Composer attachment and retry copy. Registered after the runtime helpers so
 * both classic scripts and deferred app scripts can resolve these keys. */
if (typeof window.i18nRegister === "function") {
  window.i18nRegister({
    "上传中": "Uploading",
    "上传失败": "Upload failed",
    "附件上传失败": "Attachment upload failed",
    "图片上传失败": "Image upload failed",
    "附件上传失败：{detail}": "Attachment upload failed: {detail}",
    "图片上传失败：{detail}": "Image upload failed: {detail}",
    "附件上传失败，请移除后重试。": "Attachment upload failed; remove it and retry.",
    "附件上传失败，请移除后重试。{detail}": "Attachment upload failed; remove it and retry. {detail}",
    "附件过多（每类最多 8 个）。": "Too many attachments (maximum 8 per type).",
    "文件超过 10MB 上限": "File exceeds 10MB",
    "重试": "Retry",
    "移除 {name}": "Remove {name}",
    "预览图片 {name}": "Preview image {name}",
    "图片附件": "Image attachments"
  });
}
