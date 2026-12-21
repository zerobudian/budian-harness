(function () {
  if (typeof window === "undefined" || window.BudianRouter) return;

  const store = window.BudianClientStore || null;
  const listeners = new Set();

  function locationObject() {
    try { return typeof location !== "undefined" && location ? location : null; } catch (_) { return null; }
  }

  function locationHash() {
    const loc = locationObject();
    return loc && typeof loc.hash === "string" ? loc.hash : "";
  }

  function historyObject() {
    try { return typeof history !== "undefined" && history ? history : null; } catch (_) { return null; }
  }

  function historyState() {
    const historyRef = historyObject();
    try { return historyRef && historyRef.state ? historyRef.state : null; } catch (_) { return null; }
  }

  function sessionHash(id) {
    return "#session/" + encodeURIComponent(String(id || ""));
  }

  function sessionIdFromHash(hash) {
    if (typeof hash !== "string" || !hash.startsWith("#session/")) return null;
    try { return decodeURIComponent(hash.slice("#session/".length)) || null; } catch (_) { return null; }
  }

  function parseHash(hash) {
    const value = typeof hash === "string" ? hash : locationHash();
    if (value === "#settings") return { page: "settings", hash: value };
    if (value === "#usage") return { page: "usage", hash: value };
    const sessionId = sessionIdFromHash(value);
    if (sessionId) return { page: "session", id: sessionId, hash: value };
    return { page: "home", hash: "" };
  }

  function cleanReturnHash(hash, targetPage) {
    if (typeof hash !== "string" || !hash) return "";
    const parsed = parseHash(hash);
    if (targetPage === "settings") {
      return parsed.page === "session" ? parsed.hash : "";
    }
    if (targetPage === "usage") {
      if (parsed.page === "settings" || parsed.page === "session") return parsed.hash;
      return "";
    }
    return "";
  }

  function underlyingSession(hash) {
    const route = parseHash(hash);
    if (route.page !== "settings" && route.page !== "usage") return null;
    const state = historyState();
    if (state && typeof state.sessionId === "string" && state.sessionId) return state.sessionId;
    if (state && typeof state.returnHash === "string") {
      const fromReturn = parseHash(state.returnHash);
      if (fromReturn.page === "session") return fromReturn.id;
    }
    return null;
  }

  function buildHistoryState(targetHash, options) {
    const route = parseHash(targetHash);
    const currentHash = locationHash();
    const currentRoute = parseHash(currentHash);
    const currentState = historyState();
    const activeSession = currentRoute.page === "session"
      ? currentRoute.id
      : (currentState && typeof currentState.sessionId === "string" ? currentState.sessionId : underlyingSession(currentHash));
    if (route.page === "session") return { page: "session", id: route.id };
    if (route.page === "home") return { page: "home" };
    if (route.page === "settings") {
      let returnHash = options.returnHash;
      if (returnHash === undefined) {
        if (currentRoute.page === "settings") returnHash = currentState && currentState.returnHash || "";
        else if (currentRoute.page === "usage") returnHash = currentState && currentState.returnHash || "";
        else returnHash = currentRoute.page === "session" ? currentHash : "";
      }
      const sessionId = options.sessionId !== undefined ? options.sessionId : activeSession;
      const fromApp = options.fromApp !== undefined ? Boolean(options.fromApp) : Boolean(options.push);
      return { page: "settings", returnHash: cleanReturnHash(returnHash, "settings"), sessionId: sessionId || null, fromApp };
    }
    if (route.page === "usage") {
      let returnHash = options.returnHash;
      if (returnHash === undefined) {
        if (currentRoute.page === "settings") returnHash = "#settings";
        else if (currentRoute.page === "usage") returnHash = currentState && currentState.returnHash || "";
        else if (currentRoute.page === "session") returnHash = currentHash;
        else returnHash = "";
      }
      const sessionId = options.sessionId !== undefined ? options.sessionId : activeSession;
      const fromApp = options.fromApp !== undefined ? Boolean(options.fromApp) : Boolean(options.push);
      return { page: "usage", returnHash: cleanReturnHash(returnHash, "usage"), sessionId: sessionId || null, fromApp };
    }
    return { page: "home" };
  }

  function publishRoute(route, state) {
    const value = Object.assign({}, route, { sessionId: state && state.sessionId ? state.sessionId : (route.page === "session" ? route.id : null) });
    if (store) store.set("route", value);
  }

  function navigate(target, options) {
    const opts = options || {};
    const route = parseHash(typeof target === "string" ? target : "");
    const targetHash = route.page === "home" ? "" : route.hash;
    const state = buildHistoryState(targetHash, opts);
    const historyRef = historyObject();
    const loc = locationObject();
    let updated = false;
    if (historyRef) {
      try {
        const base = (loc && loc.pathname || "/") + (loc && loc.search || "");
        if (opts.push && typeof historyRef.pushState === "function") {
          historyRef.pushState(state, "", base + targetHash);
          updated = true;
        } else if (!opts.push && typeof historyRef.replaceState === "function") {
          historyRef.replaceState(state, "", base + targetHash);
          updated = true;
        }
      } catch (_) { /* history may be unavailable (tests / embedded views) */ }
    }
    if (!updated && loc && "hash" in loc) {
      try {
        if (loc.hash !== targetHash) loc.hash = targetHash;
        updated = typeof loc.hash === "string" && loc.hash === targetHash;
      } catch (_) { /* virtual location may be read-only */ }
    }
    if (!updated) {
      // History 被拒且 hash 也无法更新时不能发布新路由，否则 store 与地址栏脱节。
      return null;
    }
    publishRoute(route, state);
    return state;
  }

  function push(target, options) {
    return navigate(target, Object.assign({}, options || {}, { push: true }));
  }

  function replace(target, options) {
    return navigate(target, options);
  }

  function back() {
    const historyRef = historyObject();
    try {
      if (historyRef && typeof historyRef.back === "function") {
        historyRef.back();
        return true;
      }
    } catch (_) { /* ignore */ }
    return false;
  }

  function current() {
    const hash = locationHash();
    const route = parseHash(hash);
    const state = historyState();
    return Object.assign({}, route, {
      sessionId: route.page === "session"
        ? route.id
        : (state && state.sessionId ? state.sessionId : underlyingSession(hash))
    });
  }

  function onRoute(listener) {
    if (typeof listener !== "function") return () => {};
    listeners.add(listener);
    return () => listeners.delete(listener);
  }

  function notifyRouteChange(source) {
    const route = current();
    const state = historyState();
    publishRoute(route, state || {});
    for (const listener of Array.from(listeners)) {
      try { listener(route, state, source); } catch (error) { try { console.warn("[client-router]", error); } catch (_) { /* noop */ } }
    }
  }

  function handlePopState() {
    notifyRouteChange("popstate");
  }

  window.addEventListener("popstate", handlePopState);

  const router = {
    parseHash,
    sessionHash,
    sessionIdFromHash,
    current,
    state: historyState,
    underlyingSession,
    navigate,
    push,
    replace,
    back,
    onRoute
  };

  publishRoute(parseHash(locationHash()), historyState() || {});
  window.BudianRouter = router;
})();
