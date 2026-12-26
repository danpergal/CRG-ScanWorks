// Recortes y línea de corte. Los recortes manuales se guardan en proporción (0..1) de cada parte de la página.
function activeZone(s) {
  return s.is_double ? "full" : pv.activeHalf;
}

function zonesOf(s) {
  return s.is_double ? ["full"] : ["left", "right"];
}

function getSplitX(w, s) {
  const r = Math.max(0.15, Math.min(0.85, Number(s.split_ratio)));
  return Math.max(1, Math.min(w - 1, Math.round(w * r)));
}

// Sitio y tamaño de una parte dentro de la previsualización, en píxeles del original.
function getZone(key, s) {
  const raw = pv.zones[key] || {};
  const zone = { x: raw.display_x || 0, y: raw.display_y || 0, width: raw.width || pv.imgW, height: raw.height || pv.imgH };
  if (pv.splitDrag && key !== "full") {
    // Mientras se arrastra el corte, las medidas del servidor son las del corte anterior.
    const delta = getSplitX(pv.sourceW, s) - pv.splitDrag.splitX;
    zone.width = Math.max(1, zone.width + (key === "left" ? delta : -delta));
    if (key === "right") zone.x += delta;
  }
  return zone;
}

const isValidRelBox = value => Array.isArray(value) && value.length === 4 && value.every(Number.isFinite) &&
  value[2] > value[0] && value[3] > value[1];

function getManualRel(s, key) {
  const modes = s.manual_crop_modes;
  const rel = key === "full" ? modes.full : modes.split[key];
  return isValidRelBox(rel) ? rel : null;
}

function setManualRel(s, key, rel) {
  if (key === "full") s.manual_crop_modes.full = rel;
  else if (rel) s.manual_crop_modes.split[key] = rel;
  else delete s.manual_crop_modes.split[key];
}

function setManualBox(s, key, box) {
  const zone = getZone(key, s);
  setManualRel(s, key, [box[0] / zone.width, box[1] / zone.height, box[2] / zone.width, box[3] / zone.height]);
}

// Lo que se guardará de una parte: { box, kind }. kind: "manual", "auto" o "none" (la página entera).
// Con «Misma altura», las mitades automáticas se alinean igual que en alinear_mitades (core/crop.py).
const ALINEADO_MAX = 0.03;

function getCrop(s, key) {
  const crop = getOwnCrop(s, key);
  if (key === "full" || crop.kind !== "auto" || pv.uniformMode !== "Alturas") return crop;
  const other = getOwnCrop(s, key === "left" ? "right" : "left").box;
  const [x1, y1, x2, y2] = crop.box;
  const height = y2 - y1, extra = height - (other[3] - other[1]);
  if (extra <= 0 || extra > ALINEADO_MAX * height) return crop;
  const top = Math.floor((y1 + y2 - (height - extra) + 1) / 2);
  return { kind: "auto", box: [x1, top, x2, top + height - extra] };
}

function getOwnCrop(s, key) {
  const zone = getZone(key, s);
  const rel = getManualRel(s, key);
  if (rel) {
    return { kind: "manual", box: [rel[0] * zone.width, rel[1] * zone.height, rel[2] * zone.width, rel[3] * zone.height].map(Math.round) };
  }
  const auto = s.crop && (pv.splitDrag ? pv.splitDrag.autoBoxes[key] : pv.autoBoxes[key]);
  if (auto) return { kind: "auto", box: [...auto] };
  return { kind: "none", box: [0, 0, zone.width, zone.height] };
}

async function resetManualCrop() {
  const s = currentSetting();
  if (!getManualRel(s, activeZone(s))) return;
  beginPageHistory();
  setManualRel(s, activeZone(s), null);
  drawPreviewCanvas();
}

function alignHalfHeights() {
  const s = currentSetting();
  if (s.is_double !== false) { alert("Activa primero «Dividir en 2»."); return; }
  if (!pv.imgW) return;
  // La caja más pequeña es la referencia. La mayor se reduce alrededor de su centro; nunca se amplía una caja, para
  // no incorporar márgenes negros o zonas ajenas al dibujo.
  const boxes = { left: getCrop(s, "left").box, right: getCrop(s, "right").box };
  const target = Math.min(...Object.values(boxes).map(b => Math.max(1, b[3] - b[1])));
  beginPageHistory();
  Object.entries(boxes).forEach(([key, b]) => {
    const y1 = Math.max(0, Math.min(getZone(key, s).height - target, Math.round((b[1] + b[3] - target) / 2)));
    setManualBox(s, key, [b[0], y1, b[2], y1 + target]);
  });
  drawPreviewCanvas();
}

// Copia los recortes manuales de esta página a las siguientes del mismo tipo (o aún sin clasificar).
function copyManualCropToAll() {
  const s = currentSetting();
  const keys = zonesOf(s).filter(key => getManualRel(s, key));
  if (!keys.length) {
    alert(s.is_double ? "Ajusta manualmente el marco de esta página antes de copiarlo."
                      : "Ajusta manualmente al menos una de las dos cajas antes de copiar.");
    return;
  }
  const what = s.is_double ? "esta caja manual" : keys.length === 2 ? "las dos cajas manuales" : "solo la mitad ajustada manualmente";
  const kind = s.is_double ? "que se detecten como 1 página" : "que se dividan en 2";
  if (!confirm(`¿Copiar ${what} desde esta página hasta el final (incluidas las páginas en automático ${kind})?`)) return;
  let applied = 0;
  for (let idx = pv.idx + 1; idx < pv.files.length; idx++) {
    const dst = pv.settings[idx];
    if (dst.is_double !== s.is_double && dst.is_double !== "auto") continue;
    if (!!dst.union !== !!s.union || isAbsorbed(idx)) continue;       // otra proporción, o ya no sale por separado
    beginPageHistory(idx);
    keys.forEach(key => setManualRel(dst, key, [...getManualRel(s, key)]));
    applied++;
  }
  alert(`Recorte copiado a ${applied} páginas a partir de la ${pv.idx + 1}.`);
}

// ---------------------------------------------------------------------------
// Línea de corte
// ---------------------------------------------------------------------------
function startSplitDrag(s) {
  const boxes = Object.fromEntries(["left", "right"].map(key => [key, getCrop(s, key)]));
  pv.splitDrag = { splitX: getSplitX(pv.sourceW, s), boxes, autoBoxes: {} };
}

// Mueve el corte. `finished`: false mientras se arrastra (solo se redibuja) y true al soltar (se pide la imagen).
async function setSplitPct(pct, finished) {
  const s = currentSetting();
  if (s.is_double !== false || !pv.imgW) return;
  if (!pv.splitDrag) startSplitDrag(s);
  s.split_ratio = Math.max(20, Math.min(80, Math.round(pct * 10) / 10)) / 100;
  s.split_ratio_manual = true;  // el ajuste manual manda sobre el detectado
  // Los marcos se quedan sobre el mismo dibujo: se parte siempre de la instantánea para no acumular errores.
  const delta = getSplitX(pv.sourceW, s) - pv.splitDrag.splitX;
  Object.entries(pv.splitDrag.boxes).forEach(([key, { kind, box }]) => {
    if (kind === "none") return;
    const width = getZone(key, s).width;
    const shift = key === "right" ? delta : 0;
    const x1 = Math.max(0, Math.min(width - 1, box[0] - shift));
    const x2 = Math.max(x1 + 1, Math.min(width, box[2] - shift));
    const moved = [x1, box[1], x2, box[3]];
    if (kind === "manual") setManualBox(s, key, moved);
    else pv.splitDrag.autoBoxes[key] = moved;
  });
  syncPreviewControls();
  if (finished) {
    await finishSplitDrag();
  } else {
    schedulePreviewCanvasDraw();
  }
}

async function finishSplitDrag() {
  pv.splitDrag = null;
  await fetchPreviewBaseImage(false);
}

function stepSplit(delta) {
  beginPageHistory();
  setSplitPct(Number(currentSetting().split_ratio) * 100 + delta, true);
}

function centerSplit() {
  beginPageHistory();
  setSplitPct(50, true);
}

function copySplitPositionToFollowingPages() {
  const src = currentSetting();
  if (src.is_double !== false) {
    alert("Activa primero «Dividir en 2» y ajusta la línea de división.");
    return;
  }
  const targets = pv.files.map((_, idx) => idx).filter(idx => idx > pv.idx && pv.settings[idx].is_double !== true);
  if (!targets.length) {
    alert("No hay páginas en modo dividido después de esta.");
    return;
  }
  const pct = (src.split_ratio * 100).toFixed(1);
  if (!confirm(`¿Aplicar el corte al ${pct}% desde la página ${pv.idx + 1} hasta el final, solo a páginas divididas o pendientes de clasificación? Se conservarán los demás ajustes.`)) return;
  beginPageHistory();
  src.split_ratio_manual = true;
  targets.forEach(idx => {
    beginPageHistory(idx);
    pv.settings[idx].split_ratio = src.split_ratio;
    pv.settings[idx].split_ratio_manual = true;
  });
  alert(`Posición de división (${pct}%) aplicada a ${targets.length} páginas más. Puedes ajustar cada una por separado.`);
}
