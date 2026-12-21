"use strict";

// 桌面端（Tauri）外壳：网页端继续在桌面窗口内显示；只有跳转到**外部页面**
// （http/https 且不是本地应用源）时，才交给系统默认浏览器打开。
// 覆盖三类入口：普通/中键点击外链、window.open(外链)、以及「先开 about:blank
// 再替换 location」的官网跳转（设置 → 关于）。普通浏览器中本脚本不做任何事。
(() => {
  function tauriInvoke() {
    try {
      const internals = window.__TAURI_INTERNALS__;
      if (internals && typeof internals.invoke === "function") {
        return (cmd, args) => internals.invoke(cmd, args);
      }
      const legacy = window.__TAURI__ && window.__TAURI__.core;
      if (legacy && typeof legacy.invoke === "function") {
        return (cmd, args) => legacy.invoke(cmd, args);
      }
    } catch (_) {}
    return null;
  }

  const invoke = tauriInvoke();
  if (!invoke) return;

  let appOrigin = "";
  try { appOrigin = new URL(window.location.href).origin; } catch (_) {}

  function externalHttpUrl(raw) {
    if (raw === null || raw === undefined) return null;
    try {
      const url = new URL(String(raw), window.location.href);
      if (url.protocol !== "http:" && url.protocol !== "https:") return null;
      // 同源链接留在桌面窗口内；只拦截离开本地应用源的地址。
      if (appOrigin && url.origin === appOrigin) return null;
      return url.href;
    } catch (_) {
      return null;
    }
  }

  function openExternal(url) {
    try {
      const result = invoke("open_external_url", { url });
      if (result && typeof result.catch === "function") result.catch(() => {});
    } catch (_) {}
  }

  const originalOpen = typeof window.open === "function" ? window.open.bind(window) : null;

  function navigateBlankPopup(next, target, features) {
    const raw = String(next === null || next === undefined ? "" : next).trim();
    if (!raw || raw.toLowerCase() === "about:blank") return;
    const dest = externalHttpUrl(raw);
    if (dest) {
      openExternal(dest);
      return;
    }
    // 同源或非 http 导航不交给系统浏览器；保持与直接 window.open 一致的回退。
    if (originalOpen) {
      try { originalOpen(String(next), target, features); } catch (_) {}
    }
  }

  function createBlankPopup(target, features) {
    let closed = false;
    const popupDocument = {
      readyState: "complete",
      title: "",
      open() { return popupDocument; },
      close() {},
      write() {},
      writeln() {},
      body: { innerHTML: "", textContent: "", appendChild() {} },
      documentElement: {},
    };
    const popupLocation = {
      get href() { return "about:blank"; },
      set href(next) { navigateBlankPopup(next, target, features); },
      replace(next) { navigateBlankPopup(next, target, features); },
      assign(next) { navigateBlankPopup(next, target, features); },
      toString() { return "about:blank"; },
    };
    const popup = {
      get closed() { return closed; },
      opener: null,
      focus() {},
      blur() {},
      close() { closed = true; },
      document: popupDocument,
    };
    Object.defineProperty(popup, "location", {
      enumerable: true,
      configurable: true,
      get() { return popupLocation; },
      set(next) { navigateBlankPopup(next, target, features); },
    });
    popup.window = popup;
    popup.self = popup;
    popupDocument.defaultView = popup;
    return popup;
  }

  window.open = function (url, target, features) {
    const href = externalHttpUrl(url);
    if (href) {
      openExternal(href);
      return null;
    }
    const raw = String(url === null || url === undefined ? "" : url).trim().toLowerCase();
    if (raw === "" || raw === "about:blank") {
      // about:blank 通常会被紧接着定位到真正的目标；返回轻量替身，把
      // location.replace/assign 交给系统浏览器，避免把桌面窗口导航走。
      return createBlankPopup(target, features);
    }
    return originalOpen ? originalOpen(url, target, features) : null;
  };

  function interceptLink(event) {
    if (!event || event.defaultPrevented) return;
    const middle = event.type === "auxclick";
    if (middle) {
      if (event.button !== 1) return;
    } else if (event.button !== undefined && event.button !== 0) {
      return;
    }
    const target = event.target;
    const anchor = target && typeof target.closest === "function" ? target.closest("a[href]") : null;
    if (!anchor) return;
    if (anchor.hasAttribute && (anchor.hasAttribute("download") || anchor.hasAttribute("data-local-link"))) return;
    const href = anchor.getAttribute("href");
    if (!href || href.charAt(0) === "#") return;
    const dest = externalHttpUrl(href);
    if (!dest) return;
    event.preventDefault();
    if (typeof event.stopPropagation === "function") event.stopPropagation();
    openExternal(dest);
  }

  document.addEventListener("click", interceptLink, true);
  document.addEventListener("auxclick", interceptLink, true);
})();
