/* remote-control.js · 局域网共享弹窗
 *
 * 复用 index.html 的同一个 dialog、同一个服务、同一个 8787 端口。
 * 本机浏览器负责管理开关与设备；局域网浏览器经 /lan-pair 配对后进入同一个前端。
 */
(function () {
  "use strict";

  if (typeof i18nRegister === "function") {
    i18nRegister({
      "远程控制": "Remote control",
      "局域网共享": "LAN sharing",
      "切换局域网共享": "Toggle LAN sharing",
      "让同一局域网内的设备通过浏览器访问这台电脑上的工作区、对话和聊天。": "Let devices on the same LAN open this computer's workspaces, conversations and chats in a browser.",
      "正在读取共享状态…": "Loading sharing status…",
      "读取共享状态失败：{detail}": "Could not load sharing status: {detail}",
      "读取共享状态失败": "Could not load sharing status",
      "重试": "Retry",
      "当前服务只监听本机，无法接受局域网连接。请通过 start.sh 或桌面端启动后重试。": "This service listens on localhost only and cannot accept LAN connections. Start it via start.sh or the desktop app and try again.",
      "未检测到可用的局域网 IPv4 地址，请确认设备已连接 Wi-Fi 或局域网。": "No LAN IPv4 address was found. Check that this device is connected to Wi-Fi or a local network.",
      "访问地址": "Access address",
      "复制": "Copy",
      "已复制": "Copied",
      "复制失败，请手动复制": "Copy failed; copy it manually",
      "未检测到可用地址": "No address available",
      "配对码": "Pairing code",
      "约 {seconds} 秒后刷新": "Refreshes in about {seconds}s",
      "约 {minutes} 分钟后刷新": "Refreshes in about {minutes} min",
      "刷新": "Refresh",
      "配对码会自动刷新；已经配对的设备不会因此掉线。": "The pairing code refreshes automatically; already-paired devices stay connected.",
      "最高同时在线设备数": "Maximum online devices",
      "保存": "Save",
      "默认 3 台；调低后超出上限的设备会先断开最近不活跃的设备。": "Default is 3. Lowering the limit disconnects the least recently active devices first.",
      "设备数需为 {min}–{max} 之间的整数": "Number of devices must be an integer from {min} to {max}",
      "已保存最高同时在线设备数": "Maximum online devices saved",
      "在线设备": "Online devices",
      "暂无设备连接": "No devices connected",
      "已记住的设备（离线）": "Remembered devices (offline)",
      "暂无已记住的设备": "No remembered devices",
      "在线": "Online",
      "离线": "Offline",
      "免配对": "Remembered",
      "已连接": "Connected",
      "已连接 · {count} 个页面": "Connected · {count} tabs",
      "离线 · 重新打开页面时无需配对码": "Offline · no pairing code needed when reopening",
      "以后无需配对码": "Skip pairing next time",
      "取消免配对": "Require pairing code again",
      "断开连接": "Disconnect",
      "已断开该设备": "Device disconnected",
      "已设置为免配对设备": "Device remembered; pairing code will be skipped",
      "已取消免配对": "Device will require the pairing code again",
      "已刷新配对码": "Pairing code refreshed",
      "开启局域网共享？": "Turn on LAN sharing?",
      "局域网内其他设备可以访问此电脑上的工作区和对话。": "Other devices on the LAN can access workspaces and conversations on this computer.",
      "HTTP 明文传输：同一局域网中的其他人可能窃取或篡改消息、文件和工作区内容。": "Plain HTTP: other people on the same LAN may steal or tamper with messages, files and workspace content.",
      "只应在你信任的网络中开启；不需要时请及时关闭。": "Only enable this on a network you trust, and turn it off when not needed.",
      "不再提醒": "Don't remind me again",
      "知道了": "Got it",
      "取消": "Cancel",
      "关闭局域网共享后，所有已连接设备会立刻断开，已记住的设备也会被清除。": "Turning off LAN sharing disconnects all devices immediately and clears remembered devices.",
      "已关闭局域网共享": "LAN sharing turned off",
      "局域网共享已开启": "LAN sharing turned on",
      "关闭局域网共享": "Turn off LAN sharing",
      "开启局域网共享": "Turn on LAN sharing",
      "安全提示": "Security note",
      "HTTPS 已启用（内网 CA）": "HTTPS enabled (local CA)",
      "连接已加密。新设备首次访问前需要安装并信任本机的内网 CA 证书。": "The connection is encrypted. New devices must install and trust this computer's local CA certificate before their first visit.",
      "HTTPS 使用本机内网 CA；新设备首次访问前需要安装并信任该 CA 证书。": "HTTPS uses this computer's local CA; new devices must install and trust that CA certificate before their first visit.",
      "局域网设备": "LAN device",
      "网络错误，请稍后重试": "Network error; please try again later",
      "请求失败（HTTP {status}）": "Request failed (HTTP {status})",
      "刷新配对码": "Refresh pairing code",
      "连接已失效，请刷新页面": "The connection has expired; refresh the page"
    });
  }

  var WARN_KEY = "budian.remote.share.warningAck";
  var POLL_MS = 2000;
  var HEARTBEAT_MS = 20000;

  var rootEl = null;
  var state = null;
  var warningOpen = false;
  var busy = false;
  var pollTimer = null;
  var heartbeatTimer = null;
  var heartbeatBound = false;
  var refreshSeq = 0;
  var appliedRefreshSeq = 0;
  var stateEpoch = 0;

  function $(id) { return document.getElementById(id); }
  function esc(value) {
    if (typeof escapeHTML === "function") return escapeHTML(String(value == null ? "" : value));
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;" }[ch];
    });
  }
  function iconHtml(name) { return typeof icon === "function" ? icon(name) : ""; }
  function notify(message) {
    if (typeof toast === "function") {
      try { toast(message); return; } catch (_) { /* 使用下方兜底 */ }
    }
    var stack = $("toastStack");
    if (stack) {
      var item = document.createElement("div");
      item.className = "toast-item";
      item.textContent = message;
      stack.appendChild(item);
      setTimeout(function () { item.remove(); }, 2600);
    }
  }
  function warnAcknowledged() {
    try { return localStorage.getItem(WARN_KEY) === "1"; } catch (_) { return false; }
  }
  function rememberWarningAck() {
    try { localStorage.setItem(WARN_KEY, "1"); } catch (_) { /* 隐私模式仍可本次确认 */ }
  }

  // ---- requests ------------------------------------------------------
  async function request(path, options) {
    var opts = options || {};
    var init = {
      method: opts.method || "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers: Object.assign({ Accept: "application/json" }, opts.headers || {})
    };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = typeof opts.body === "string" ? opts.body : JSON.stringify(opts.body);
    }
    try {
      var response = await fetch(path, init);
      var data = null;
      try { data = await response.json(); } catch (_) { data = null; }
      return { ok: response.ok, status: response.status, data: data };
    } catch (error) {
      return { ok: false, status: 0, data: null };
    }
  }

  function resultMessage(result) {
    if (result && result.data && typeof result.data.detail === "string" && result.data.detail) {
      return result.data.detail;
    }
    if (!result || result.status === 0) return t("网络错误，请稍后重试");
    return t("请求失败（HTTP {status}）", { status: result ? result.status : "?" });
  }

  // ---- rendering -----------------------------------------------------
  function switchHtml(s) {
    var on = Boolean(s && s.enabled);
    var canEnable = Boolean(s && s.available && !s.bind_required);
    var disabled = warningOpen || Boolean(busy) || (!on && !canEnable);
    return '<button type="button" class="remote-switch' + (on ? " on" : "") + '" role="switch" aria-checked="' +
      (on ? "true" : "false") + '" aria-label="' + esc(t("切换局域网共享")) + '" data-remote-action="toggle"' +
      (disabled ? " disabled" : "") + ' title="' + esc(t("切换局域网共享")) + '"><span aria-hidden="true"></span></button>';
  }

  function httpsNoteHtml() {
    return '<p class="remote-note secure"><strong>' + esc(t("HTTPS 已启用（内网 CA）")) + '</strong> ' +
      esc(t("连接已加密。新设备首次访问前需要安装并信任本机的内网 CA 证书。")) + '</p>';
  }

  function warningHtml(s) {
    var transportBullet = s && s.secure
      ? t("HTTPS 使用本机内网 CA；新设备首次访问前需要安装并信任该 CA 证书。")
      : t("HTTP 明文传输：同一局域网中的其他人可能窃取或篡改消息、文件和工作区内容。");
    return '<section class="remote-warning" role="alertdialog" aria-labelledby="remoteWarningTitle">' +
      '<h3 id="remoteWarningTitle">' + esc(t("开启局域网共享？")) + '</h3>' +
      '<ul>' +
      '<li>' + esc(t("局域网内其他设备可以访问此电脑上的工作区和对话。")) + '</li>' +
      '<li>' + esc(transportBullet) + '</li>' +
      '<li>' + esc(t("只应在你信任的网络中开启；不需要时请及时关闭。")) + '</li>' +
      '</ul>' +
      '<label class="remote-check"><input type="checkbox" id="remoteWarningAck">' + esc(t("不再提醒")) + '</label>' +
      '<div class="remote-actions">' +
      '<button type="button" class="remote-btn" data-remote-action="cancel-warning">' + esc(t("取消")) + '</button>' +
      '<button type="button" class="remote-btn primary" data-remote-action="confirm-enable">' + esc(t("知道了")) + '</button>' +
      '</div></section>';
  }

  function deviceRowHtml(device) {
    var online = Boolean(device.online);
    var trusted = Boolean(device.trusted);
    var badges = online
      ? '<span class="remote-badge online-dot">' + esc(t("在线")) + '</span>'
      : '<span class="remote-badge offline">' + esc(t("离线")) + '</span>';
    if (trusted) badges += '<span class="remote-badge trust">' + esc(t("免配对")) + '</span>';
    var meta = online
      ? (Number(device.session_count) > 1
        ? t("已连接 · {count} 个页面", { count: device.session_count })
        : t("已连接"))
      : t("离线 · 重新打开页面时无需配对码");
    var actions = '<button type="button" class="remote-btn" data-remote-action="' +
      (trusted ? "untrust" : "trust") + '" data-remote-id="' + esc(device.id) + '">' +
      esc(t(trusted ? "取消免配对" : "以后无需配对码")) + '</button>';
    if (online) {
      actions += '<button type="button" class="remote-btn danger" data-remote-action="disconnect" data-remote-id="' +
        esc(device.id) + '">' + esc(t("断开连接")) + '</button>';
    }
    return '<div class="remote-device"><div class="remote-device-main">' +
      '<div class="remote-device-name">' + esc(device.name || "局域网设备") + badges + '</div>' +
      '<div class="remote-device-meta">' + esc(meta) + '</div>' +
      '</div><div class="remote-device-actions">' + actions + '</div></div>';
  }

  function enabledHtml(s) {
    var code = s.pairing_code || "—";
    var address = s.address || "";
    var expires = Math.max(0, Number(s.pairing_code_expires_in) || 0);
    var expiryText = expires >= 60
      ? t("约 {minutes} 分钟后刷新", { minutes: Math.ceil(expires / 60) })
      : t("约 {seconds} 秒后刷新", { seconds: expires });
    var min = Number(s.max_online_min) || 1;
    var cap = Number(s.max_online_cap) || 10;
    var max = Number(s.max_online) || 3;
    var online = [];
    var remembered = [];
    (s.devices || []).forEach(function (device) {
      if (device.online) online.push(device);
      else if (device.trusted) remembered.push(device);
    });

    var addressCard = '<section class="remote-card" aria-label="' + esc(t("访问地址")) + '">' +
      '<div class="remote-row"><span class="remote-label">' + esc(t("访问地址")) + '</span>' +
      '<div class="remote-actions"><button type="button" class="remote-btn" data-remote-action="copy" data-remote-copy="' +
      esc(address) + '"' + (address ? "" : " disabled") + '>' + iconHtml("copy") + esc(t("复制")) + '</button></div></div>' +
      '<div class="remote-value">' + esc(address || t("未检测到可用地址")) + '</div>' +
      '<div class="remote-row"><span class="remote-label">' + esc(t("配对码")) + '</span>' +
      '<span class="remote-muted">' + esc(expiryText) + '</span></div>' +
      '<div class="remote-code-row"><span class="remote-code">' + esc(code) + '</span>' +
      '<div class="remote-actions">' +
      '<button type="button" class="remote-btn" data-remote-action="copy" data-remote-copy="' + esc(code) + '">' +
      iconHtml("copy") + esc(t("复制")) + '</button>' +
      '<button type="button" class="remote-btn" data-remote-action="rotate" title="' + esc(t("刷新配对码")) + '">' +
      iconHtml("retry") + esc(t("刷新")) + '</button>' +
      '</div></div>' +
      '<p class="remote-muted">' + esc(t("配对码会自动刷新；已经配对的设备不会因此掉线。")) + '</p>' +
      '</section>';

    var limitCard = '<div class="remote-limit">' +
      '<label class="remote-label" for="remoteMaxOnline">' + esc(t("最高同时在线设备数")) + '</label>' +
      '<div class="remote-limit-control">' +
      '<input id="remoteMaxOnline" type="number" inputmode="numeric" min="' + min + '" max="' + cap +
      '" step="1" value="' + max + '" aria-label="' + esc(t("最高同时在线设备数")) + '">' +
      '<button type="button" class="remote-btn primary" data-remote-action="save-limit">' + esc(t("保存")) + '</button>' +
      '</div></div>' +
      '<p class="remote-muted">' + esc(t("默认 3 台；调低后超出上限的设备会先断开最近不活跃的设备。")) + '</p>';

    var onlineCard = '<section class="remote-card" aria-label="' + esc(t("在线设备")) + '">' +
      '<div class="remote-row"><span class="remote-label">' + esc(t("在线设备")) + '</span>' +
      '<span class="remote-muted">' + esc(String(online.length)) + ' / ' + esc(String(max)) + '</span></div>' +
      (online.length
        ? '<div class="remote-devices">' + online.map(deviceRowHtml).join("") + '</div>'
        : '<p class="remote-empty">' + esc(t("暂无设备连接")) + '</p>') +
      '</section>';

    var rememberedCard = remembered.length
      ? '<section class="remote-card" aria-label="' + esc(t("已记住的设备（离线）")) + '">' +
        '<div class="remote-row"><span class="remote-label">' + esc(t("已记住的设备（离线）")) + '</span>' +
        '<span class="remote-muted">' + esc(String(remembered.length)) + '</span></div>' +
        '<div class="remote-devices">' + remembered.map(deviceRowHtml).join("") + '</div>' +
        '</section>'
      : '';

    var offHost = "";
    if (!s.available && !s.bind_required) {
      offHost = '<p class="remote-note warn">' + esc(t("未检测到可用的局域网 IPv4 地址，请确认设备已连接 Wi-Fi 或局域网。")) + '</p>';
    }

    return '<section class="remote-card">' + limitCard + '</section>' +
      addressCard +
      (s.secure
        ? httpsNoteHtml()
        : '<p class="remote-note warn"><strong>' + esc(t("安全提示")) + '</strong> ' +
          esc(t("HTTP 明文传输：同一局域网中的其他人可能窃取或篡改消息、文件和工作区内容。")) + '</p>') +
      onlineCard + rememberedCard +
      '<p class="remote-note">' + esc(t("关闭局域网共享后，所有已连接设备会立刻断开，已记住的设备也会被清除。")) + '</p>' +
      offHost;
  }

  function render() {
    if (!rootEl) return;
    if (!state) {
      setRootHtml('<div class="remote-loading">' + esc(t("正在读取共享状态…")) + '</div>');
      return;
    }
    var s = state;
    var canEnable = Boolean(s.available && !s.bind_required);
    var hostNote = "";
    if (!s.enabled && !canEnable) {
      hostNote = s.bind_required
        ? t("当前服务只监听本机，无法接受局域网连接。请通过 start.sh 或桌面端启动后重试。")
        : t("未检测到可用的局域网 IPv4 地址，请确认设备已连接 Wi-Fi 或局域网。");
    }
    var hero = '<div class="remote-hero"><div class="remote-hero-copy">' +
      '<h3 class="remote-hero-title">' + iconHtml("remote") + '<span>' + esc(t("局域网共享")) + '</span></h3>' +
      '<p>' + esc(t("让同一局域网内的设备通过浏览器访问这台电脑上的工作区、对话和聊天。")) + '</p>' +
      '</div>' + switchHtml(s) + '</div>';
    var body;
    if (warningOpen) {
      body = warningHtml(s);
    } else if (s.enabled) {
      body = enabledHtml(s);
    } else {
      body = (s.secure
        ? httpsNoteHtml()
        : '<p class="remote-note warn"><strong>' + esc(t("安全提示")) + '</strong> ' +
          esc(t("HTTP 明文传输：同一局域网中的其他人可能窃取或篡改消息、文件和工作区内容。")) + '</p>') +
        (hostNote ? '<p class="remote-note warn">' + esc(hostNote) + '</p>' : "");
    }
    setRootHtml(hero + body);
  }

  function renderLoadError(message) {
    if (!rootEl) return;
    setRootHtml('<div class="remote-error"><div>' +
      esc(t("读取共享状态失败：{detail}", { detail: message })) + '</div>' +
      '<button type="button" class="remote-btn" data-remote-action="retry">' + esc(t("重试")) + '</button></div>');
  }

  // ---- focus preservation across innerHTML updates -------------------
  function captureFocus() {
    if (!rootEl || typeof document === "undefined") return null;
    var active = document.activeElement;
    if (!active || active === rootEl || !rootEl.contains || !rootEl.contains(active)) return null;
    var descriptor = {
      id: active.id || "",
      action: active.getAttribute ? (active.getAttribute("data-remote-action") || "") : "",
      remoteId: active.getAttribute ? (active.getAttribute("data-remote-id") || "") : "",
      copy: active.getAttribute ? (active.getAttribute("data-remote-copy") || "") : ""
    };
    try {
      if (typeof active.selectionStart === "number") {
        descriptor.selectionStart = active.selectionStart;
        descriptor.selectionEnd = active.selectionEnd;
      }
    } catch (_) {}
    return descriptor;
  }

  function findFocusTarget(descriptor) {
    if (!rootEl || !descriptor) return null;
    var target = null;
    if (descriptor.id) {
      target = $(descriptor.id);
      if (target && !(rootEl.contains && rootEl.contains(target))) target = null;
    }
    if (target || !descriptor.action) return target;
    var nodes = rootEl.querySelectorAll ? rootEl.querySelectorAll("[data-remote-action]") : [];
    for (var index = 0; index < nodes.length; index += 1) {
      var node = nodes[index];
      if (node.getAttribute("data-remote-action") !== descriptor.action) continue;
      if (descriptor.action === "copy" && (node.getAttribute("data-remote-copy") || "") !== descriptor.copy) continue;
      if (descriptor.remoteId && (node.getAttribute("data-remote-id") || "") !== descriptor.remoteId) continue;
      if (!descriptor.remoteId && node.hasAttribute && node.hasAttribute("data-remote-id")) continue;
      return node;
    }
    return null;
  }

  function isFocusableControl(target) {
    if (!target || typeof target.focus !== "function") return false;
    if (target.disabled) return false;
    if (target.hasAttribute && target.hasAttribute("disabled")) return false;
    if (target.getAttribute) {
      if (target.getAttribute("type") === "hidden") return false;
      var tabindex = target.getAttribute("tabindex");
      if (tabindex !== null && Number(tabindex) < 0) return false;
    }
    return true;
  }

  function firstAvailableControl() {
    if (!rootEl || typeof rootEl.querySelectorAll !== "function") return null;
    var candidates = rootEl.querySelectorAll("button, input, textarea, select, [tabindex]");
    for (var index = 0; index < candidates.length; index += 1) {
      if (isFocusableControl(candidates[index])) return candidates[index];
    }
    return null;
  }

  function focusControl(target, descriptor) {
    try {
      target.focus({ preventScroll: true });
      if (descriptor && typeof descriptor.selectionStart === "number" && typeof target.setSelectionRange === "function") {
        target.setSelectionRange(descriptor.selectionStart, descriptor.selectionEnd);
      }
    } catch (_) {
      try { target.focus(); } catch (_) {}
    }
  }

  function restoreFocus(descriptor) {
    if (!descriptor || !rootEl) return;
    var target = findFocusTarget(descriptor);
    if (target && isFocusableControl(target)) {
      focusControl(target, descriptor);
      return;
    }
    if (target) {
      var fallback = firstAvailableControl();
      if (fallback) focusControl(fallback);
    }
  }

  function setRootHtml(html) {
    if (!rootEl) return;
    var focus = captureFocus();
    rootEl.innerHTML = html;
    restoreFocus(focus);
  }

  // ---- actions -------------------------------------------------------
  async function refreshState(silent) {
    if (!rootEl) return false;
    var root = rootEl;
    var seq = ++refreshSeq;
    var epochAtStart = stateEpoch;
    var result = await request("/api/remote");
    if (!rootEl || rootEl !== root || seq < appliedRefreshSeq) return false;
    if (epochAtStart !== stateEpoch) return false;
    if (result.ok && result.data && typeof result.data === "object") {
      appliedRefreshSeq = seq;
      state = result.data;
      render();
      return true;
    }
    if (!silent) {
      if (state) notify(resultMessage(result));
      else renderLoadError(resultMessage(result));
    }
    return false;
  }

  function applyActionState(next) {
    if (!rootEl) return false;
    stateEpoch += 1;
    state = next;
    render();
    return true;
  }

  async function enableShare(rememberAck) {
    if (!state || busy) return;
    var root = rootEl;
    busy = true;
    if (rootEl) render();
    var result = await request("/api/remote/enable", {
      method: "POST",
      body: { max_online: Number(state.max_online) || 3 }
    });
    if (!rootEl || rootEl !== root) return;
    busy = false;
    if (result.ok) {
      warningOpen = false;
      if (rememberAck) rememberWarningAck();
      applyActionState(result.data);
      notify(t("局域网共享已开启"));
      return;
    }
    notify(resultMessage(result));
    await refreshState(true);
  }

  async function disableShare() {
    if (!state || busy) return;
    var root = rootEl;
    busy = true;
    if (rootEl) render();
    var result = await request("/api/remote/disable", { method: "POST", body: {} });
    if (!rootEl || rootEl !== root) return;
    busy = false;
    if (result.ok) {
      warningOpen = false;
      applyActionState(result.data);
      notify(t("已关闭局域网共享"));
      return;
    }
    notify(resultMessage(result));
    await refreshState(true);
  }

  async function saveLimit() {
    var input = $("remoteMaxOnline");
    if (!input || !state) return;
    var root = rootEl;
    var value = Number(input.value);
    var min = Number(state.max_online_min) || 1;
    var cap = Number(state.max_online_cap) || 10;
    if (!Number.isInteger(value) || value < min || value > cap) {
      notify(t("设备数需为 {min}–{max} 之间的整数", { min: min, max: cap }));
      input.focus();
      return;
    }
    busy = true;
    var result = await request("/api/remote", { method: "PATCH", body: { max_online: value } });
    if (!rootEl || rootEl !== root) return;
    busy = false;
    if (result.ok) {
      applyActionState(result.data);
      notify(t("已保存最高同时在线设备数"));
      return;
    }
    notify(resultMessage(result));
    await refreshState(true);
  }

  async function rotateCode() {
    if (busy) return;
    var root = rootEl;
    busy = true;
    var result = await request("/api/remote/rotate-code", { method: "POST", body: {} });
    if (!rootEl || rootEl !== root) return;
    busy = false;
    if (result.ok) {
      applyActionState(result.data);
      notify(t("已刷新配对码"));
      return;
    }
    notify(resultMessage(result));
    await refreshState(true);
  }

  async function deviceAction(action, deviceId) {
    if (!deviceId || busy) return;
    var path = "/api/remote/devices/" + encodeURIComponent(deviceId);
    var options;
    if (action === "disconnect") {
      options = { method: "POST", body: {} };
    } else if (action === "trust") {
      options = { method: "POST", body: {} };
    } else {
      options = { method: "DELETE" };
    }
    var root = rootEl;
    busy = true;
    var result = await request(path + (action === "disconnect" ? "/disconnect" : "/trust"), options);
    if (!rootEl || rootEl !== root) return;
    busy = false;
    if (result.ok) {
      applyActionState(result.data);
      notify(t(action === "disconnect" ? "已断开该设备" : action === "trust" ? "已设置为免配对设备" : "已取消免配对"));
      return;
    }
    notify(resultMessage(result));
    await refreshState(true);
  }

  async function copyValue(text) {
    if (!text) return;
    var copied = false;
    if (typeof zdCopyText === "function") {
      try { copied = await zdCopyText(text); } catch (_) { copied = false; }
    } else if (navigator.clipboard && navigator.clipboard.writeText) {
      try { await navigator.clipboard.writeText(text); copied = true; } catch (_) { copied = false; }
    }
    notify(t(copied ? "已复制" : "复制失败，请手动复制"));
  }

  function beginEnable() {
    if (!state || state.enabled) return;
    if (!state.available || state.bind_required) {
      notify(state.bind_required
        ? t("当前服务只监听本机，无法接受局域网连接。请通过 start.sh 或桌面端启动后重试。")
        : t("未检测到可用的局域网 IPv4 地址，请确认设备已连接 Wi-Fi 或局域网。"));
      return;
    }
    if (warnAcknowledged()) {
      enableShare();
      return;
    }
    warningOpen = true;
    render();
    // 首次警告让「不再提醒」成为可键盘访问的下一步。
    requestAnimationFrame(function () {
      var checkbox = $("remoteWarningAck");
      if (checkbox) checkbox.focus({ preventScroll: true });
    });
  }

  function handleAction(target) {
    if (!target) return;
    var action = target.getAttribute("data-remote-action");
    if (!action) return;
    if (action === "copy") {
      copyValue(target.getAttribute("data-remote-copy") || "");
      return;
    }
    if (action === "toggle") {
      if (!state || warningOpen || busy) return;
      if (state.enabled) disableShare(); else beginEnable();
      return;
    }
    if (action === "cancel-warning") {
      warningOpen = false;
      if (state) render();
      return;
    }
    if (action === "confirm-enable") {
      var checkbox = $("remoteWarningAck");
      var rememberAck = Boolean(checkbox && checkbox.checked);
      warningOpen = false;
      enableShare(rememberAck);
      return;
    }
    if (action === "retry") {
      refreshState(false);
      return;
    }
    if (!state || busy) return;
    if (action === "save-limit") { saveLimit(); return; }
    if (action === "rotate") { rotateCode(); return; }
    if (action === "disconnect" || action === "trust" || action === "untrust") {
      deviceAction(action, target.getAttribute("data-remote-id") || "");
    }
  }

  document.addEventListener("click", function (event) {
    if (!rootEl) return;
    var target = event.target && event.target.closest ? event.target.closest("[data-remote-action]") : null;
    if (!target || !rootEl.contains(target)) return;
    event.preventDefault();
    handleAction(target);
  }, true);

  // ---- lifecycle / polling ------------------------------------------
  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function startPolling() {
    stopPolling();
    pollTimer = setInterval(function () {
      if (!rootEl || document.hidden || warningOpen || busy) return;
      var active = document.activeElement;
      if (active && active.id === "remoteMaxOnline" && rootEl.contains(active)) return;
      refreshState(true);
    }, POLL_MS);
  }

  function closeRemoteDialog() {
    stopPolling();
    rootEl = null;
    state = null;
    warningOpen = false;
    busy = false;
  }

  window.openRemoteShareDialog = async function () {
    var dlg = $("dialog");
    if (!dlg || typeof dialog !== "function") return;
    if (rootEl) {
      // 弹窗已打开时再触发入口，不叠第二套弹窗。
      refreshState(false);
      return;
    }
    dialog(t("远程控制"), '<div id="remoteShareRoot" class="remote-share"><div class="remote-loading">' +
      esc(t("正在读取共享状态…")) + '</div></div>');
    rootEl = $("remoteShareRoot");
    state = null;
    warningOpen = false;
    busy = false;
    dlg.addEventListener("close", closeRemoteDialog, { once: true });
    await refreshState(false);
    if (rootEl) startPolling();
  };

  // ---- LAN heartbeat -------------------------------------------------
  function isLocalBrowser() {
    var hostname = String(location.hostname || "").toLowerCase().replace(/^\[|\]$/g, "");
    return hostname === "localhost" || hostname === "::1" || hostname === "0.0.0.0" || /^127\./.test(hostname);
  }

  function startHeartbeat() {
    if (heartbeatTimer !== null || isLocalBrowser()) return;
    var inFlight = false;
    async function beat() {
      if (inFlight) return;
      inFlight = true;
      try {
        var response = await fetch("/api/lan/heartbeat", {
          method: "POST",
          cache: "no-store",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: "{}"
        });
        if (response.status === 401 || response.status === 403) {
          // 共享关闭、会话失效或被主端断开：重新加载，让配对页/未开启提示接管。
          location.reload();
        }
      } catch (_) {
        // 短暂断网继续由下次心跳与 WebSocket 重连处理；不能在这里无限重载。
      } finally {
        inFlight = false;
      }
    }
    if (!heartbeatBound) {
      heartbeatBound = true;
      document.addEventListener("visibilitychange", function () {
        if (!document.hidden) beat();
      });
    }
    beat();
    heartbeatTimer = setInterval(beat, HEARTBEAT_MS);
  }

  startHeartbeat();
})();
