// Páginas dobles escaneadas en dos veces. La primera página guarda en `union` con cuál se junta; la segunda deja de
// salir por separado. El servidor une los escaneos y el editor los trata como uno solo.
function isAbsorbed(idx) {
  return idx > 0 && pv.settings[idx - 1]?.union?.file === pv.files[idx] && !isAbsorbed(idx - 1);
}

const canJoin = idx => idx + 1 < pv.files.length && !pv.settings[idx].union && !pv.settings[idx + 1].union && !isAbsorbed(idx);

function joinWithNext(idx) {
  if (!canJoin(idx)) return;
  beginPageHistory(idx);
  const s = pv.settings[idx], next = pv.settings[idx + 1];
  const antes = Object.fromEntries(
    ["rot", "is_double", "detector_info", "manual_angle", "half_angles", "manual_crop_modes"].map(key => [key, s[key]]));
  Object.assign(s, {
    union: { file: next.file, rots: [s.rot, next.rot], derecha_primero: pv.oriental, fijo: false, dx: 0, dy: 0, antes },
    rot: "Sin rotación", is_double: true, detector_info: null, manual_angle: 0, half_angles: {},
    manual_crop_modes: { full: null, split: {} }, reviewed: false,
  });
  afterJoinChange(idx);
}

function separatePages(idx) {
  const s = pv.settings[idx];
  if (!s.union) return;
  beginPageHistory(idx);
  Object.assign(s, s.union.antes, { union: null });
  afterJoinChange(idx);
}

function toggleJoin(idx = pv.idx) {
  if (pv.settings[idx].union) separatePages(idx);
  else joinWithNext(idx);
}

// La unión se guarda siempre en la primera de las dos páginas: el editor pasa a ella.
function joinWithPrevious() {
  if (pv.idx > 0) joinWithNext(pv.idx - 1);
}

function afterJoinChange(idx) {
  drawGrid();
  if (gridOpen()) continueReview();
  if (idx === pv.idx || idx + 1 === pv.idx) reloadCurrentPage(idx);
}

function swapJoinedSides() {
  const s = currentSetting();
  if (!s.union) return;
  beginPageHistory();
  const ahora = pv.join ? pv.join.right_first : s.union.derecha_primero;
  Object.assign(s.union, { derecha_primero: !ahora, fijo: true, dx: 0, dy: 0 });
  fetchPreviewBaseImage(false);
}

// Mueve el escaneo de la derecha respecto al otro. Con Mayús, de 10 en 10 píxeles.
let nudgeTimer = null;

function nudgeJoin(dx, dy, ev) {
  const s = currentSetting();
  if (!s.union) return;
  const paso = ev?.shiftKey ? 10 : 1;
  beginPageHistory();
  s.union.dx += dx * paso;
  s.union.dy += dy * paso;
  syncJoinControls();
  // Mientras se pulsa se ve una imagen reducida; al parar llega la completa, con su recorte.
  fetchPreviewBaseImage(true);
  clearTimeout(nudgeTimer);
  nudgeTimer = setTimeout(() => { if (editorOpen() && s === currentSetting()) fetchPreviewBaseImage(false); }, 700);
}

function resetJoinFit() {
  const s = currentSetting();
  if (!s.union || (!s.union.dx && !s.union.dy)) return;
  beginPageHistory();
  s.union.dx = s.union.dy = 0;
  syncJoinControls();
  fetchPreviewBaseImage(false);
}

// ---------------------------------------------------------------------------
// Mover con el ratón. El servidor manda las dos páginas por separado y el navegador las vuelve a componer en cada
// movimiento; la imagen definitiva, con su recorte, se pide al terminar.
// ---------------------------------------------------------------------------
const joinLayersKey = s => previewCacheKey(pv.files[pv.idx], { ...s, union: { ...s.union, dx: 0, dy: 0 } });

async function toggleJoinMove() {
  const s = currentSetting();
  if (pv.joinMove) {
    pv.joinMove = pv.joinDrag = null;
    canvasEl.style.cursor = "default";
    setPreviewStatus("");
    syncJoinControls();
    await fetchPreviewBaseImage(false);
    return;
  }
  if (!s.union || !s.is_double || !pv.imgObj || pv.joinLoading) return;
  if (pv.showOriginal) await toggleOriginalComparison();
  if (pv.twoClickActive) setTwoClickMeasure(false);
  const key = joinLayersKey(s), base = { dx: s.union.dx, dy: s.union.dy };
  const angle = Number(pv.detectedAngles.full || 0) + Number(s.manual_angle || 0);
  const vigente = () => editorOpen() && s === currentSetting() && s.union && key === joinLayersKey(s);
  pv.joinLoading = true;
  setPreviewStatus("Preparando las dos páginas…");
  try {
    const data = await requestPreview({ rel_path: pv.files[pv.idx], settings: s, angle }, "/api/join_layers");
    const [left, right] = await Promise.all([decodeImage(data.left_b64, "webp"), decodeImage(data.right_b64)]);
    if (!vigente()) return;
    pv.joinMove = { key, base, angle, rot: s.rot, left, right, width: data.width, height: data.height };
    setPreviewStatus("Arrastra la página derecha hasta su sitio. Con más zoom el movimiento es más fino.");
    drawPreviewCanvas();
  } catch (err) {
    if (vigente()) setPreviewStatus(`No se puede mover la página: ${err.message}`, true);
  } finally {
    pv.joinLoading = false;
    syncJoinControls();
  }
}

// Al pedir la vista previa: si solo ha cambiado la posición, basta con recolocar la página. Si no, se deja de mover.
function keepMovingJoin() {
  if (!pv.joinMove) return false;
  const s = currentSetting();
  if (s.union && pv.joinMove.key === joinLayersKey(s)) {
    syncJoinControls();
    drawPreviewCanvas();
    return true;
  }
  pv.joinMove = pv.joinDrag = null;
  syncJoinControls();
  return false;
}

// Los píxeles de la unión se guardan antes de girar la página: aquí se pasa de unos ejes a otros.
const GIROS = { "90° horario": [0, 1], "180°": [-1, 0], "90° antihorario": [0, -1] };

function joinToView([x, y], { angle, rot }) {
  const [c, s] = GIROS[rot] || [1, 0], a = angle * Math.PI / 180;
  const [u, v] = [c * x - s * y, s * x + c * y];
  return [Math.cos(a) * u + Math.sin(a) * v, -Math.sin(a) * u + Math.cos(a) * v];
}

function viewToJoin([x, y], { angle, rot }) {
  const [c, s] = GIROS[rot] || [1, 0], a = angle * Math.PI / 180;
  const [u, v] = [Math.cos(a) * x - Math.sin(a) * y, Math.sin(a) * x + Math.cos(a) * y];
  return [c * u + s * v, -s * u + c * v];
}

function drawJoinLayers(move, { cw, ch, ox, oy, dw, dh }) {
  baseCanvasKey = null;
  const { union } = currentSetting();
  const [x, y] = joinToView([union.dx - move.base.dx, union.dy - move.base.dy], move);
  const ctx = baseCanvasEl.getContext("2d");
  ctx.fillStyle = "#cbd5e1";
  ctx.fillRect(0, 0, cw, ch);
  // Se deja asomar la página que se mueve fuera de la imagen; la izquierda no se mueve.
  ctx.drawImage(move.right, ox + x * dw / move.width, oy + y * dh / move.height, dw, dh);
  ctx.drawImage(move.left, ox, oy, dw, dh);
}

function startJoinDrag(ev) {
  const { union } = currentSetting();
  pv.joinDrag = { x: ev.clientX, y: ev.clientY, dx: union.dx, dy: union.dy, moved: false };
  canvasEl.style.cursor = "grabbing";
}

function dragJoin(ev) {
  const drag = pv.joinDrag;
  if (!drag) {
    canvasEl.style.cursor = "grab";
    return;
  }
  const x = ev.clientX - drag.x, y = ev.clientY - drag.y;
  if (!drag.moved) {
    if (Math.hypot(x, y) < 2) return;
    drag.moved = true;
    beginPageHistory();
  }
  const scale = pv.joinMove.width / pv.drawRect.dw;
  const [dx, dy] = viewToJoin([x * scale, y * scale], pv.joinMove);
  const limit = v => Math.max(-2000, Math.min(2000, Math.round(v)));      // el mismo tope que en el servidor
  const { union } = currentSetting();
  union.dx = limit(drag.dx + dx);
  union.dy = limit(drag.dy + dy);
  syncJoinControls();
  schedulePreviewCanvasDraw();
}

function endJoinDrag() {
  pv.joinDrag = null;
  canvasEl.style.cursor = "grab";
  scheduleDraft();
}

function syncJoinControls() {
  const s = currentSetting(), union = s.union;
  const button = document.getElementById("btnJoin");
  button.textContent = union ? "Separar las dos páginas" : "Unir con la página siguiente";
  button.disabled = !union && !canJoin(pv.idx);
  const previous = document.getElementById("btnJoinPrev");
  previous.hidden = !!union;
  previous.disabled = pv.idx === 0 || !canJoin(pv.idx - 1);
  document.getElementById("joinFit").hidden = !union;
  const move = document.getElementById("btnJoinMove");
  move.textContent = `Mover con el ratón: ${pv.joinMove ? "ON" : "OFF"}`;
  move.className = `${pv.joinMove ? "btn-primary" : "btn-light"} btn-sm`;
  move.disabled = !s.is_double || !!pv.joinLoading;
  if (!union) return;
  const mm = (valor, mas, menos) => valor ? `${Math.abs(valor)} px ${valor > 0 ? mas : menos}` : "";
  const manual = [mm(union.dx, "a la derecha", "a la izquierda"), mm(union.dy, "abajo", "arriba")].filter(Boolean).join(" y ");
  const auto = !pv.join ? "Encajando…" : pv.join.overlap
    ? "Encajadas por el dibujo que se repite en los dos escaneos."
    : "Los escaneos no comparten dibujo: se han juntado por el borde. Revisa la unión.";
  document.getElementById("lblJoin").textContent = auto + (manual ? ` Página derecha movida ${manual}.` : "");
}
