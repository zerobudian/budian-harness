"use strict";

(() => {
  const version = "1.3";
  const STYLE_HREF = "assets/xiaolan-ui.css?v=20261229a";
  function ensureStyle() {
    if (typeof document === "undefined" || !document.head || typeof document.createElement !== "function") return;
    if (typeof document.querySelector === "function" && document.querySelector('link[data-xiaolan-ui-style]')) return;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = STYLE_HREF;
    link.setAttribute("data-xiaolan-ui-style", "");
    document.head.appendChild(link);
  }
  ensureStyle();
  const santaHatMarkup = '<g class="xiaolan-santa-hat" data-holiday="none" aria-hidden="true" transform="rotate(-5 106 36)"><path d="M71 32 C76 13 92 5 111 7 C130 9 142 22 151 36 L137 33 Z" fill="#D9434F"/><path d="M85 29 C88 17 98 10 111 10" fill="none" stroke="#FF8B92" stroke-width="4.5" stroke-linecap="round" opacity=".55"/><rect x="62" y="29" width="85" height="13" rx="6.5" fill="#FFF7EA" stroke="#E8DAC1" stroke-width="1.5"/><circle cx="153" cy="38" r="9" fill="#FFF7EA" stroke="#E8DAC1" stroke-width="1.5"/></g>';
  const newYearCrownMarkup = '<g class="xiaolan-newyear-crown" data-holiday="none" aria-hidden="true"><path d="M69 34 L63 8 L85 22 L95 3 L105 22 L127 8 L121 34 Z" fill="#F4C542" stroke="#D89B1E" stroke-width="2" stroke-linejoin="round"/><rect x="68" y="30" width="54" height="9" rx="4.5" fill="#E7A91E"/><circle cx="95" cy="14" r="3.6" fill="#E0525D"/><circle cx="76" cy="27" r="2.4" fill="#FFF7EA"/><circle cx="114" cy="27" r="2.4" fill="#FFF7EA"/></g>';
  const svgMarkup = '<svg xmlns="http://www.w3.org/2000/svg" width="190" height="190" viewBox="0 0 190 190" aria-hidden="true" focusable="false"><rect width="190" height="190" rx="45.6" fill="#3479E3"/><g class="xiaolan-eyes" fill="#fff"><rect x="64" y="47.5" width="23" height="54" rx="11.5"/><rect x="103" y="47.5" width="23" height="54" rx="11.5"/></g>' + santaHatMarkup + newYearCrownMarkup + '</svg>';
  const instances = new Map();
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const points = [
    [37, 0], [-37, 0], [28, 33], [-28, 33], [27, -25],
    [-27, -25], [0, 38], [0, -26], [0, 0]
  ];
  const randomBetween = (minimum, maximum) => minimum + Math.random() * (maximum - minimum);
  let frameId = null;

  function holidayValue() {
    const value = document.documentElement.getAttribute("data-budian-holiday");
    return value === "christmas" || value === "newyear" ? value : "none";
  }

  function holidayActive() {
    return holidayValue() !== "none";
  }

  function syncHolidayHats(root = document) {
    const holiday = holidayValue();
    for (const [selector, name] of [
      [".xiaolan-santa-hat", "christmas"],
      [".xiaolan-newyear-crown", "newyear"],
    ]) {
      const active = holiday === name;
      for (const piece of root.querySelectorAll(selector)) {
        if (piece.dataset) piece.dataset.holiday = active ? name : "none";
        else piece.setAttribute("data-holiday", active ? name : "none");
        piece.style.display = active ? "" : "none";
      }
    }
  }

  function mount(host) {
    host.dataset.xiaolanVersion = version;
    host.classList.add("xiaolan-ready");
    host.innerHTML = svgMarkup;
    const svg = host.firstElementChild;
    syncHolidayHats(host);
    const eyes = svg.querySelector(".xiaolan-eyes");
    const origin = performance.now();
    const motion = {
      host, svg, eyes, origin,
      x: 0, y: 0, targetX: 0, targetY: 0,
      nextGaze: 500, lastPointer: -10000,
      blinkStart: -10000, nextBlink: 2300,
      speed: 0.035, previous: 0, index: 8
    };
    function look(event) {
      const rect = svg.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const minY = holidayActive() ? -6 : -26;
      motion.targetX = Math.max(-38, Math.min(38, ((event.clientX - rect.left) / rect.width - 0.5) * 115));
      motion.targetY = Math.max(minY, Math.min(38, ((event.clientY - rect.top) / rect.height - 0.3915789474) * 110));
      motion.lastPointer = performance.now() - origin;
      motion.speed = 0.05;
      motion.nextGaze = motion.lastPointer + 2600;
    }
    svg.addEventListener("pointermove", look);
    svg.addEventListener("pointerdown", event => {
      svg.setPointerCapture(event.pointerId);
      look(event);
    });
    instances.set(host, motion);
  }

  function sync() {
    const selector = `.budian:not([data-xiaolan-version='${version}'])`;
    for (const host of document.querySelectorAll(selector)) {
      mount(host);
    }
    for (const [host] of instances) {
      if (!host.isConnected) instances.delete(host);
    }
    if (instances.size && frameId === null) {
      frameId = requestAnimationFrame(frame);
    }
  }

  function frame(now) {
    frameId = null;
    for (const [host, motion] of instances) {
      if (!host.isConnected) {
        instances.delete(host);
        continue;
      }
      const time = now - motion.origin;
      const delta = Math.min(40, time - (motion.previous || time));
      motion.previous = time;
      const following = time - motion.lastPointer < 2000;
      if (!following && time > motion.nextGaze) {
        motion.index = (motion.index + 1 + Math.floor(Math.random() * 8)) % 9;
        [motion.targetX, motion.targetY] = points[motion.index];
        motion.speed = randomBetween(0.023, 0.045);
        motion.nextGaze = time + randomBetween(2000, 3600);
        if (Math.random() < 0.18) {
          motion.targetX = 0;
          motion.targetY = 0;
          motion.nextGaze = time + randomBetween(2600, 4200);
        }
      }
      if (time > motion.nextBlink) {
        motion.blinkStart = time;
        motion.nextBlink = time + randomBetween(2800, 6500);
      }
      if (reduced.matches && !following) {
        motion.targetX = 0;
        motion.targetY = 0;
      }
      const minY = holidayActive() ? -6 : -26;
      if (motion.targetY < minY) motion.targetY = minY;
      const smoothing = 1 - Math.pow(1 - motion.speed, delta / 16.67);
      motion.x += (motion.targetX - motion.x) * smoothing;
      motion.y += (motion.targetY - motion.y) * smoothing;
      const blink = Math.max(0, 1 - Math.abs(time - motion.blinkStart - 140) / 140);
      const scale = reduced.matches ? 1 : 1 - 0.94 * blink;
      motion.eyes.setAttribute(
        "transform",
        "translate(" + motion.x + " " + motion.y + ") translate(95 74.5) scale(1 " + scale + ") translate(-95 -74.5)"
      );
    }
    if (instances.size) frameId = requestAnimationFrame(frame);
  }

  sync();
  document.addEventListener("budian:holiday", () => syncHolidayHats());
  new MutationObserver(sync).observe(document.body, { childList: true, subtree: true });
})();
