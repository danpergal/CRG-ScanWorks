// Dibujo del lienzo del editor y manejo con el ratón y el teclado.
const canvasEl = document.getElementById("pvCanvas");
const baseCanvasEl = document.getElementById("pvBaseCanvas");
const viewportEl = document.getElementById("canvasViewport");
const editorOpen = () => document.getElementById("pvModal").classList.contains("open");

function captureBaseViewportSize() {
  // Se resta un margen fijo para que el tamaño nunca oscile al aparecer o desaparecer las barras de desplazamiento.
  const rect = viewportEl.getBoundingClientRect();
  if (rect.width > 100 && rect.height > 100) {
    pv.baseVw = Math.floor(rect.width - 18);
    pv.baseVh = Math.floor(rect.height - 18);
  }
}

function setZoom(val) {
  const nextZoom = Math.max(50, Math.min(250, Math.round(val)));
  if (nextZoom === pv.zoom) return;
  // Conservar el centro relativo al hacer zoom para evitar saltos bruscos
  const center = (pos, visible, total) => total > visible ? (pos + visible / 2) / total : 0.5;
  const relX = center(viewportEl.scrollLeft, viewportEl.clientWidth, viewportEl.scrollWidth);
  const relY = center(viewportEl.scrollTop, viewportEl.clientHeight, viewportEl.scrollHeight);
  pv.zoom = nextZoom;
  document.getElementById("sldZoom").value = pv.zoom;
  document.getElementById("lblZoom").textContent = `${pv.zoom}%`;
  drawPreviewCanvas();
  viewportEl.scrollLeft = pv.zoom > 100 ? Math.max(0, relX * viewportEl.scrollWidth - viewportEl.clientWidth / 2) : 0;
  viewportEl.scrollTop = pv.zoom > 100 ? Math.max(0, relY * viewportEl.scrollHeight - viewportEl.clientHeight / 2) : 0;
}

// ---------------------------------------------------------------------------
// Dibujo
// ---------------------------------------------------------------------------
// Agrupa los repintados que provoca el ratón: algunos generan muchos eventos por segundo. ~30 FPS bastan.
let previewDrawRaf = 0;
let previewDrawLastTime = 0;
function schedulePreviewCanvasDraw() {
  if (previewDrawRaf) return;
  previewDrawRaf = requestAnimationFrame(timestamp => {
    previewDrawRaf = 0;
    if (timestamp - previewDrawLastTime < 1000 / 30) {
      schedulePreviewCanvasDraw();
      return;
    }
    previewDrawLastTime = timestamp;
    drawPreviewCanvas();
  });
}

function drawCanvasMessage(text, color) {
  baseCanvasKey = null;
  baseCanvasEl.getContext("2d").clearRect(0, 0, baseCanvasEl.width, baseCanvasEl.height);
  const ctx = canvasEl.getContext("2d");
  ctx.clearRect(0, 0, canvasEl.width, canvasEl.height);
  ctx.fillStyle = color;
  ctx.font = "14px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(text, canvasEl.width / 2, canvasEl.height / 2);
  ctx.textAlign = "start";
}

// La página se dibuja en una capa aparte: durante los arrastres solo se repintan las guías y los recortes.
let baseCanvasKey = null;
function drawBaseLayer(image, { cw, ch, ox, oy, dw, dh }) {
  const key = [image, cw, ch, ox, oy, dw, dh];
  if (baseCanvasKey && key.every((value, i) => value === baseCanvasKey[i])) return;
  baseCanvasKey = key;
  const ctx = baseCanvasEl.getContext("2d");
  ctx.fillStyle = "#cbd5e1";
  ctx.fillRect(0, 0, cw, ch);
  ctx.fillStyle = "rgba(15, 23, 42, 0.16)";
  ctx.fillRect(ox + 2, oy + 3, dw, dh);
  ctx.drawImage(image, ox, oy, dw, dh);
}

function drawPreviewCanvas() {
  const image = pv.showOriginal ? pv.originalImgObj : pv.imgObj;
  if (!image) return;
  const moving = pv.showOriginal ? null : pv.joinMove;
  const imageW = pv.showOriginal ? image.naturalWidth : moving ? moving.width : pv.imgW;
  const imageH = pv.showOriginal ? image.naturalHeight : moving ? moving.height : pv.imgH;
  if (!pv.baseVw || !pv.baseVh) captureBaseViewportSize();
  const vw = Math.max(300, pv.baseVw);
  const vh = Math.max(250, pv.baseVh);
  const scale = Math.min(vw / imageW, vh / imageH) * (pv.zoom / 100);
  const dw = Math.max(1, Math.round(imageW * scale));
  const dh = Math.max(1, Math.round(imageH * scale));
  const cw = Math.max(vw, dw) + 16;
  const ch = Math.max(vh, dh) + 16;
  const ox = Math.round((cw - dw) / 2);
  const oy = Math.round((ch - dh) / 2);

  // Un píxel de lienzo por píxel CSS, para que el navegador no lo reescale.
  const stage = document.getElementById("canvasStage");
  for (const el of [stage, baseCanvasEl, canvasEl]) {
    el.style.width = `${cw}px`;
    el.style.height = `${ch}px`;
  }
  for (const layer of [baseCanvasEl, canvasEl]) {
    if (layer.width !== cw || layer.height !== ch) {
      layer.width = cw;
      layer.height = ch;
      baseCanvasKey = null;
    }
  }
  if (moving) drawJoinLayers(moving, { cw, ch, ox, oy, dw, dh });
  else drawBaseLayer(image, { cw, ch, ox, oy, dw, dh });
  const ctx = canvasEl.getContext("2d");
  ctx.clearRect(0, 0, cw, ch);
  pv.drawRect = { ox, oy, dw, dh };
  // La vista del original va limpia: sin cajas, divisiones, guías ni mediciones.
  if (pv.showOriginal) return;

  if (moving) {
    if (pv.crosshair) drawCrosshair(ctx);
    return;
  }

  const s = currentSetting();
  zonesOf(s).forEach(key => drawCrop(ctx, s, key));
  if (s.is_double === false) drawSplitLine(ctx, s);
  if (pv.crosshair) drawCrosshair(ctx);
  if (pv.twoClickActive && pv.measurePts.length) drawMeasure(ctx);
}

// Rectángulo de un recorte en píxeles del lienzo: [izquierda, arriba, derecha, abajo].
function cropOnCanvas(s, key) {
  const { ox, oy, dw, dh } = pv.drawRect;
  const zone = getZone(key, s);
  const [x1, y1, x2, y2] = getCrop(s, key).box;
  const sx = dw / pv.imgW, sy = dh / pv.imgH;
  return [ox + (zone.x + x1) * sx, oy + (zone.y + y1) * sy, ox + (zone.x + x2) * sx, oy + (zone.y + y2) * sy];
}

const ROTULOS = { manual: "RECORTE MANUAL", auto: "RECORTE AUTO", none: "SIN RECORTE" };

function drawCrop(ctx, s, key) {
  const { kind } = getCrop(s, key);
  const [x1, y1, x2, y2] = cropOnCanvas(s, key);
  const color = kind === "none" ? "#64748b" : "#16a34a";
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2.5;
  if (kind === "none") ctx.setLineDash([7, 5]);
  ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  ctx.setLineDash([]);
  ctx.font = "bold 13px sans-serif";
  ctx.fillStyle = color;
  ctx.fillText(ROTULOS[kind], x1 + 6, Math.max(16, y1 + 18));
  if (key === activeZone(s)) {
    const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, size = 8;
    ctx.fillStyle = "#22c55e";
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 1;
    [[x1, y1], [x2, y1], [x1, y2], [x2, y2], [mx, y1], [mx, y2], [x1, my], [x2, my]].forEach(([px, py]) => {
      ctx.fillRect(px - size / 2, py - size / 2, size, size);
      ctx.strokeRect(px - size / 2, py - size / 2, size, size);
    });
  }
  ctx.restore();
}

function splitLineOnCanvas(s) {
  return pv.drawRect.ox + getZone("right", s).x * pv.drawRect.dw / pv.imgW;
}

function drawSplitLine(ctx, s) {
  const { ox, oy, dh } = pv.drawRect;
  const x = splitLineOnCanvas(s);
  ctx.save();
  ctx.strokeStyle = "#ef4444";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(x, oy);
  ctx.lineTo(x, oy + dh);
  ctx.stroke();
  ctx.font = "bold 28px sans-serif";
  ctx.fillStyle = "#16a34a";
  ctx.fillText(pv.oriental ? "2" : "1", ox + 18, oy + 48);
  ctx.fillText(pv.oriental ? "1" : "2", x + 18, oy + 48);
  ctx.restore();
}

function drawCrosshair(ctx) {
  const { ox, oy, dw, dh } = pv.drawRect;
  const midX = ox + dw / 2;
  const midY = oy + dh / 2;
  ctx.save();
  ctx.strokeStyle = "#00e5ff";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.moveTo(midX, oy);
  ctx.lineTo(midX, oy + dh);
  ctx.moveTo(ox, midY);
  ctx.lineTo(ox + dw, midY);
  for (let i = 1; i < 10; i++) {
    const x = ox + i * dw / 10, y = oy + i * dh / 10;
    ctx.moveTo(x, midY - 6);
    ctx.lineTo(x, midY + 6);
    ctx.moveTo(midX - 6, y);
    ctx.lineTo(midX + 6, y);
  }
  ctx.stroke();
  ctx.restore();
}

function drawMeasure(ctx) {
  const { ox, oy, dw, dh } = pv.drawRect;
  const points = [pv.measurePts[0], pv.hoverPt].filter(Boolean)
    .map(([x, y]) => [ox + x * dw / pv.imgW, oy + y * dh / pv.imgH]);
  ctx.save();
  ctx.fillStyle = ctx.strokeStyle = "#ff1e56";
  ctx.lineWidth = 2.2;
  points.forEach(([x, y]) => {
    ctx.beginPath();
    ctx.arc(x, y, 5, 0, Math.PI * 2);
    ctx.fill();
  });
  if (points.length === 2) {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    ctx.lineTo(...points[1]);
    ctx.stroke();
  }
  ctx.restore();
}

// ---------------------------------------------------------------------------
// Ratón
// ---------------------------------------------------------------------------
const CURSORES = {
  nw: "nwse-resize", se: "nwse-resize", ne: "nesw-resize", sw: "nesw-resize",
  n: "ns-resize", s: "ns-resize", e: "ew-resize", w: "ew-resize", move: "move", new: "crosshair",
};
const TOLERANCIA_BORDE = 12;     // píxeles de pantalla, sea cual sea la resolución del escaneo
const TOLERANCIA_CORTE = 10;
const ARRASTRE_MINIMO = 4;       // por debajo de esto es un clic, no un arrastre

function pointerPosition(ev) {
  const rect = canvasEl.getBoundingClientRect();
  const { ox, oy, dw, dh } = pv.drawRect;
  const cx = ev.clientX - rect.left;
  const cy = ev.clientY - rect.top;
  const clamp = (v, max) => Math.max(0, Math.min(max, Math.round(v)));
  return { cx, cy, ix: clamp((cx - ox) / dw * pv.imgW, pv.imgW), iy: clamp((cy - oy) / dh * pv.imgH, pv.imgH) };
}

// Qué parte de un recorte hay bajo el ratón: un borde, una esquina, el interior ("move") o nada ("new").
function hitTestCrop(s, key, cx, cy) {
  const [left, top, right, bottom] = cropOnCanvas(s, key);
  const t = TOLERANCIA_BORDE;
  if (cx < left - t || cx > right + t || cy < top - t || cy > bottom + t) return "new";
  const vertical = Math.abs(cy - top) <= t ? "n" : Math.abs(cy - bottom) <= t ? "s" : "";
  const horizontal = Math.abs(cx - left) <= t ? "w" : Math.abs(cx - right) <= t ? "e" : "";
  if (vertical || horizontal) return vertical + horizontal;
  // Una página sin recorte ocupa todo: dentro de ella se dibuja un marco nuevo.
  return getCrop(s, key).kind === "none" ? "new" : "move";
}

// Decide qué hay bajo el ratón: { split: true } o { key, mode }.
function findTarget(s, { cx, cy, ix }) {
  if (s.is_double !== false) return { key: "full", mode: hitTestCrop(s, "full", cx, cy) };
  const other = pv.activeHalf === "left" ? "right" : "left";
  const splitX = splitLineOnCanvas(s);
  const onSplit = Math.abs(cx - splitX) <= TOLERANCIA_CORTE;
  // Los bordes de los recortes tienen prioridad sobre la línea de corte, y los de la mitad activa sobre la otra.
  for (const key of [pv.activeHalf, other]) {
    const mode = hitTestCrop(s, key, cx, cy);
    if (mode === "new" || mode === "move" || getCrop(s, key).kind === "none") continue;
    if (onSplit && (mode === "e" || mode === "w")) {
      // Un recorte que llega hasta la línea de corte se agarra por su tirador; en el resto se mueve la línea.
      const [left, top, right, bottom] = cropOnCanvas(s, key);
      const edge = mode === "e" ? right : left;
      const onHandle = Math.abs(cy - (top + bottom) / 2) <= TOLERANCIA_BORDE;
      if (!onHandle && Math.abs(cx - splitX) <= Math.abs(cx - edge) + 2) continue;
    }
    return { key, mode };
  }
  if (onSplit) return { split: true };
  const key = ix < getZone("right", s).x ? "left" : "right";
  return { key, mode: hitTestCrop(s, key, cx, cy) };
}

canvasEl.addEventListener("mousedown", async ev => {
  if (!pv.imgObj || ev.button === 2) return;
  if (pv.zoom > 100 && (ev.shiftKey || ev.button === 1)) {
    ev.preventDefault();
    pv.pan = { x: ev.clientX, y: ev.clientY, left: viewportEl.scrollLeft, top: viewportEl.scrollTop };
    canvasEl.style.cursor = "grabbing";
    return;
  }
  if (ev.button !== 0) return;
  if (pv.joinMove) {
    startJoinDrag(ev);
    return;
  }
  const at = pointerPosition(ev);
  const s = currentSetting();
  if (pv.twoClickActive) {
    if (pv.measurePts.length) {
      await applyTwoClickMeasurement(pv.measurePts[0], [at.ix, at.iy]);
    } else {
      pv.measurePts = [[at.ix, at.iy]];
      pv.hoverPt = [at.ix, at.iy];
      setPreviewStatus("Clic 2/2: marca el segundo punto para enderezar automáticamente.");
      drawPreviewCanvas();
    }
    return;
  }
  const target = findTarget(s, at);
  if (!target.split && target.key !== "full" && target.key !== pv.activeHalf) {
    selectHalf(target.key === firstHalf(s) ? 1 : 2);
  }
  // Nada cambia hasta que hay un arrastre de verdad: un clic suelto no borra ni mueve el recorte.
  pv.drag = { ...target, start: at, moved: false, box: target.split ? null : getCrop(s, target.key).box };
});

window.addEventListener("mousemove", ev => {
  if (!editorOpen() || !pv.imgObj || pv.showOriginal) return;
  if (pv.pan) {
    viewportEl.scrollLeft = pv.pan.left - (ev.clientX - pv.pan.x);
    viewportEl.scrollTop = pv.pan.top - (ev.clientY - pv.pan.y);
    return;
  }
  if (pv.joinMove) {
    dragJoin(ev);
    return;
  }
  const at = pointerPosition(ev);
  const s = currentSetting();
  if (pv.twoClickActive) {
    canvasEl.style.cursor = "crosshair";
    if (pv.measurePts.length) {
      pv.hoverPt = [at.ix, at.iy];
      schedulePreviewCanvasDraw();
    }
    return;
  }
  if (!pv.drag) {
    const target = findTarget(s, at);
    canvasEl.style.cursor = target.split ? "ew-resize" : CURSORES[target.mode];
    return;
  }
  if (!pv.drag.moved) {
    if (Math.hypot(at.cx - pv.drag.start.cx, at.cy - pv.drag.start.cy) < ARRASTRE_MINIMO) return;
    pv.drag.moved = true;
    beginPageHistory();
  }
  if (pv.drag.split) {
    if (!pv.splitDrag) startSplitDrag(s);
    setSplitPct((pv.splitDrag.splitX + at.ix - pv.drag.start.ix) / pv.sourceW * 100, false);
    return;
  }
  setManualBox(s, pv.drag.key, draggedBox(pv.drag, at, getZone(pv.drag.key, s)));
  schedulePreviewCanvasDraw();
});

// Recorte resultante de llevar el ratón hasta `at`, en píxeles de la parte.
function draggedBox({ mode, box, start }, at, zone) {
  const clampX = v => Math.max(0, Math.min(zone.width, v));
  const clampY = v => Math.max(0, Math.min(zone.height, v));
  const x = clampX(at.ix - zone.x), y = clampY(at.iy - zone.y);
  const x0 = clampX(start.ix - zone.x), y0 = clampY(start.iy - zone.y);
  let [x1, y1, x2, y2] = box;
  if (mode === "new") {
    return [Math.min(x0, x), Math.min(y0, y), Math.max(x0, x, Math.min(x0, x) + 1), Math.max(y0, y, Math.min(y0, y) + 1)];
  }
  if (mode === "move") {
    const dx = Math.max(-x1, Math.min(zone.width - x2, x - x0));
    const dy = Math.max(-y1, Math.min(zone.height - y2, y - y0));
    return [x1 + dx, y1 + dy, x2 + dx, y2 + dy];
  }
  if (mode.includes("n")) y1 = Math.min(y, y2 - 10);
  if (mode.includes("s")) y2 = Math.max(y, y1 + 10);
  if (mode.includes("w")) x1 = Math.min(x, x2 - 10);
  if (mode.includes("e")) x2 = Math.max(x, x1 + 10);
  return [x1, y1, x2, y2];
}

window.addEventListener("mouseup", async () => {
  if (pv.pan) {
    pv.pan = null;
    canvasEl.style.cursor = "default";
  }
  if (pv.joinDrag) endJoinDrag();
  const drag = pv.drag;
  pv.drag = null;
  if (!drag || !drag.moved) return;
  if (drag.split) {
    await finishSplitDrag();
    return;
  }
  const s = currentSetting();
  const [x1, y1, x2, y2] = getCrop(s, drag.key).box;
  if (x2 - x1 < 20 || y2 - y1 < 20) {
    // Demasiado pequeño para ser un recorte: se deja el que había.
    pv.settings[pv.idx] = historyStack("undo").pop();
    syncHistoryButtons();
  }
  drawPreviewCanvas();
});

// Ctrl + rueda cambia el zoom; la rueda sola desplaza la vista.
viewportEl.addEventListener("wheel", ev => {
  if (!ev.ctrlKey && !ev.metaKey) return;
  ev.preventDefault();
  setZoom(pv.zoom + (ev.deltaY < 0 ? 10 : -10));
}, { passive: false });

// En el control de ángulo, la rueda solo actúa si está seleccionado: así no gira la página al desplazar el panel.
const angleSlider = document.getElementById("sldAngle");
angleSlider.addEventListener("wheel", ev => {
  if (document.activeElement !== angleSlider) return;
  ev.preventDefault();
  stepAngle((ev.deltaY < 0 ? 1 : -1) * (ev.shiftKey ? 0.5 : 0.1));
}, { passive: false });

// Los controles deslizantes guardan el estado antes de empezar a moverse.
[angleSlider, document.getElementById("sldSplit")].forEach(slider => {
  slider.addEventListener("pointerdown", () => beginPageHistory());
  slider.addEventListener("keydown", ev => {
    if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(ev.key)) beginPageHistory();
  });
});

window.addEventListener("resize", () => {
  if (!editorOpen()) return;
  captureBaseViewportSize();
  drawPreviewCanvas();
});

// ---------------------------------------------------------------------------
// Teclado
// ---------------------------------------------------------------------------
window.addEventListener("keydown", ev => {
  if (!editorOpen()) return;
  if (ev.target.closest && ev.target.closest("input, select, textarea")) return;
  const key = ev.key.toLowerCase();
  if (gridOpen()) {
    if (key === "escape") closeGrid();
    return;
  }
  const actions = ev.ctrlKey || ev.metaKey ? {
    "z": () => ev.shiftKey ? redoPageEdit() : undoPageEdit(),
    "y": redoPageEdit,
    "+": () => setZoom(pv.zoom + 10),
    "=": () => setZoom(pv.zoom + 10),
    "-": () => setZoom(pv.zoom - 10),
    "0": () => setZoom(100),
  } : {
    "arrowleft": () => navigatePage(-1),
    "arrowright": () => navigatePage(1),
    "home": () => loadPreviewPage(0),
    "end": () => loadPreviewPage(pv.files.length - 1),
    "1": () => selectHalf(1),
    "2": () => selectHalf(2),
    "g": openGrid,
    "d": nextDoubtful,
    "o": toggleOriginalComparison,
    "u": () => ev.shiftKey ? joinWithPrevious() : toggleJoin(),
    "m": toggleJoinMove,
    "?": showKeyboardShortcuts,
    "r": () => updateCurrentSetting("rot", ev.shiftKey ? "90° antihorario" : "90° horario"),
    "[": () => stepAngle(-0.1),
    "{": () => stepAngle(-0.5),
    "-": () => stepAngle(-0.1),
    "_": () => stepAngle(-0.5),
    "]": () => stepAngle(0.1),
    "}": () => stepAngle(0.5),
    "+": () => stepAngle(0.1),
    "=": () => stepAngle(0.1),
    "escape": () => {
      if (pv.twoClickActive) setTwoClickMeasure(false);
      if (pv.joinMove) toggleJoinMove();
    },
  };
  if (!actions[key]) return;
  ev.preventDefault();
  actions[key]();
});
