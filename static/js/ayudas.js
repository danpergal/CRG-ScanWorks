// Tooltip con retardo (500 ms) para explicar cada control sin cuadros fijos en la interfaz
(function initDelayedTooltips() {
  let tipEl = null;
  let timer = null;
  let activeEl = null;
  let lastX = 0;
  let lastY = 0;

  function ensureTip() {
    if (!tipEl) {
      tipEl = document.createElement("div");
      tipEl.className = "app-tooltip";
      tipEl.setAttribute("role", "tooltip");
      document.body.appendChild(tipEl);
    }
    return tipEl;
  }

  function convertNativeTitle(el) {
    if (el && el.hasAttribute && el.hasAttribute("title")) {
      const val = el.getAttribute("title");
      if (val && !el.dataset.tooltip) el.dataset.tooltip = val;
      el.removeAttribute("title");
    }
  }

  function findTarget(node) {
    if (!node || !node.closest) return null;
    const el = node.closest("[data-tooltip], [title]");
    if (!el) return null;
    convertNativeTitle(el);
    return el.dataset.tooltip ? el : null;
  }

  function positionTip(el, usePointer) {
    const tip = ensureTip();
    const margin = 10;
    const rect = el.getBoundingClientRect();
    const tw = tip.offsetWidth;
    const th = tip.offsetHeight;
    let x = usePointer ? lastX + 12 : rect.left + Math.min(rect.width / 2, 120) - tw / 2;
    let y = usePointer ? lastY + 18 : rect.bottom + 8;
    if (x + tw + margin > window.innerWidth) x = window.innerWidth - tw - margin;
    if (x < margin) x = margin;
    if (y + th + margin > window.innerHeight) {
      y = usePointer ? lastY - th - 12 : rect.top - th - 8;
    }
    if (y < margin) y = margin;
    tip.style.left = Math.round(x) + "px";
    tip.style.top = Math.round(y) + "px";
  }

  function hideTip() {
    if (timer) { clearTimeout(timer); timer = null; }
    activeEl = null;
    if (tipEl) tipEl.classList.remove("visible");
  }

  function scheduleShow(el, usePointer) {
    if (activeEl === el) return;
    hideTip();
    activeEl = el;
    timer = setTimeout(() => {
      if (activeEl !== el || !document.body.contains(el)) return;
      const text = el.dataset.tooltip;
      if (!text) return;
      const tip = ensureTip();
      tip.textContent = text;
      tip.classList.add("visible");
      positionTip(el, usePointer);
    }, 500);
  }

  document.addEventListener("mouseover", (e) => {
    const target = findTarget(e.target);
    if (!target) { hideTip(); return; }
    lastX = e.clientX;
    lastY = e.clientY;
    scheduleShow(target, true);
  }, true);

  document.addEventListener("mousemove", (e) => {
    lastX = e.clientX;
    lastY = e.clientY;
    if (activeEl && tipEl && tipEl.classList.contains("visible")) {
      positionTip(activeEl, true);
    }
  }, true);

  document.addEventListener("mouseout", (e) => {
    if (!activeEl) return;
    const next = findTarget(e.relatedTarget);
    if (next !== activeEl) hideTip();
  }, true);

  document.addEventListener("focusin", (e) => {
    const target = findTarget(e.target);
    if (!target) return;
    try {
      if (!e.target.matches(":focus-visible")) return;
    } catch (_) {}
    scheduleShow(target, false);
  }, true);

  document.addEventListener("focusout", hideTip, true);
  document.addEventListener("mousedown", hideTip, true);
  document.addEventListener("click", hideTip, true);
  document.addEventListener("scroll", hideTip, true);
  window.addEventListener("blur", hideTip);
})();
