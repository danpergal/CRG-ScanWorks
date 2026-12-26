// Editor de páginas: estado, carga de la previsualización y ajustes de cada página.
const pv = {
  files: [],
  inDir: "",
  oriental: true,
  deepAnalysis: true,
  defaultDeskewMethod: "legacy",
  settings: {},              // ajustes de cada página, por su posición en `files`
  idx: 0,
  activeHalf: "right",
  previewCache: new Map(),
  // Vista
  zoom: 100,
  baseVw: 0,
  baseVh: 0,
  drawRect: null,
  crosshair: false,
  status: "",
  // Página cargada
  imgObj: null,
  imgW: 0,
  imgH: 0,
  sourceW: 0,
  autoBoxes: {},
  detectedAngles: {},
  deskewReasons: {},
  rotReason: "",
  join: null,                // cómo se han encajado los dos escaneos de una página doble
  joinMove: null,            // las dos páginas por separado, mientras se mueve una con el ratón
  zones: {},                 // tamaño y sitio de cada parte dentro de la previsualización
  // Comparación con el original
  originalImgObj: null,
  originalLoading: false,
  showOriginal: false,
  // Ratón
  twoClickActive: false,
  measurePts: [],
  hoverPt: null,
  drag: null,
  splitDrag: null,           // instantánea tomada al empezar a mover la línea de corte
  pan: null,
  // Peticiones
  inFlight: false,
  pendingFast: null,
  previewRevision: 0,
};

function currentSetting() {
  return pv.settings[pv.idx];
}

function clearLoadedPage() {
  Object.assign(pv, {
    imgObj: null, imgW: 0, imgH: 0, sourceW: 0,
    autoBoxes: {}, detectedAngles: {}, deskewReasons: {}, rotReason: "", join: null, joinMove: null, zones: {},
    originalImgObj: null, showOriginal: false,
    measurePts: [], hoverPt: null, drag: null, splitDrag: null, pan: null, joinDrag: null,
  });
  document.getElementById("pvCanvas").style.pointerEvents = "auto";
  syncComparisonButton();
}

function defaultPageMode(mode) {
  // «auto» se conserva hasta que el servidor clasifica la página.
  return { double: true, split: false }[mode] ?? "auto";
}

function openPreviewModal(params, files, asGrid, workers) {
  pv.files = files;
  pv.inDir = params.in_dir;
  pv.oriental = params.oriental;
  pv.deepAnalysis = params.deep_analysis;
  pv.uniformMode = params.uniform_mode;
  pv.defaultDeskewMethod = params.deskew_method;
  pv.previewCache.clear();
  pv.settings = {};
  files.forEach((file, idx) => {
    pv.settings[idx] = {
      file,   // el servidor aplica estos ajustes a este archivo, aunque cambie su posición en la carpeta
      rot: params.rot_mode,
      deskew: params.do_deskew,
      deskew_method: params.deskew_method,
      manual_angle: 0.0,
      half_angles: {},
      is_double: defaultPageMode(params.default_is_double),
      split_ratio: 0.5,  // en automático lo sustituye el corte detectado
      split_ratio_manual: false,
      detector_info: null,
      crop: params.do_crop,
      manual_crop_modes: { full: null, split: {} },
      pad_px: params.pad_px,
      contrast: params.contrast,
    };
  });
  resetHistory();
  offerDraft();
  resetReview(workers);
  pv.idx = 0;
  pv.zoom = 100;
  pv.crosshair = false;
  pv.twoClickActive = false;
  // Una petición de una sesión anterior puede seguir en marcha: la revisión la invalida y, al terminar, atiende la nueva.
  pv.pendingFast = null;
  pv.previewRevision++;
  clearLoadedPage();
  document.getElementById("sldZoom").value = 100;
  document.getElementById("lblZoom").textContent = "100%";
  document.getElementById("pvModal").classList.add("open");
  requestAnimationFrame(() => {
    captureBaseViewportSize();
    if (asGrid) openGrid();
    loadPreviewPage(0);
  });
}

function closePreview() {
  pv.twoClickActive = false;
  pv.measurePts = [];
  document.getElementById("pvModal").classList.remove("open");
  closeGrid();
  revision.sesion++;             // detiene el análisis de las páginas que falten
  return saveDraft();
}

function cancelPreview() {
  const saved = closePreview();
  setBusy(false);
  document.getElementById("statusLbl").textContent = saved
    ? "Editor cerrado sin exportar. Los ajustes están guardados: pulsa «Procesamiento manual» para recuperarlos."
    : "Editor cerrado sin exportar.";
}

function acceptPreview() {
  closePreview();
  launchExport(snapshotParams(false), pv.settings);
}

async function loadPreviewPage(idx) {
  const n = pv.files.length;
  let nextIdx = Math.max(0, Math.min(idx, n - 1));
  if (isAbsorbed(nextIdx)) nextIdx--;                // se ve dentro de la página a la que está unida
  if (!n || (nextIdx === pv.idx && pv.imgObj)) return;
  await showPage(nextIdx);
}

function reloadCurrentPage(idx) {
  return showPage(isAbsorbed(idx) ? idx - 1 : idx);
}

async function showPage(nextIdx) {
  const n = pv.files.length;
  // Invalida inmediatamente cualquier respuesta de la página anterior.
  pv.previewRevision++;
  pv.idx = nextIdx;
  const s = currentSetting();
  pv.activeHalf = firstHalf(s);
  document.getElementById("pvHeader").textContent = s.union
    ? `Páginas ${pv.idx + 1} y ${pv.idx + 2} de ${n}` : `Página ${pv.idx + 1} de ${n}`;
  const pageNumberInput = document.getElementById("pvPageNumber");
  pageNumberInput.max = String(n);
  pageNumberInput.value = String(pv.idx + 1);
  document.getElementById("pvFilename").textContent = pv.files[pv.idx] + (s.union ? ` + ${s.union.file}` : "");
  syncHistoryButtons();
  setPreviewStatus("Cargando previsualización…");
  // Evita mostrar la imagen anterior bajo el nombre de la nueva página.
  clearLoadedPage();
  drawCanvasMessage("Cargando previsualización…", "#64748b");
  syncPreviewControls();
  syncReviewControls();
  await fetchPreviewBaseImage(false);
}

// Mitad que se lee primero, que es la que queda seleccionada al abrir una página dividida.
function firstHalf(s) {
  return (!s.is_double && pv.oriental) ? "right" : "left";
}

function navigatePage(delta) {
  const nxt = pv.idx + delta * (delta > 0 && currentSetting().union ? 2 : 1);
  if (nxt >= 0 && nxt < pv.files.length) loadPreviewPage(nxt);
}

function goToPageNumber() {
  const input = document.getElementById("pvPageNumber");
  if (!pv.files.length) return;
  const page = Math.max(1, Math.min(pv.files.length, Math.trunc(Number(input.value) || 1)));
  input.value = String(page);
  loadPreviewPage(page - 1);
}

function setPreviewStatus(message, isError = false) {
  pv.status = message || "";
  const el = document.getElementById("pvStatus");
  el.textContent = pv.status;
  el.style.color = isError ? "#b91c1c" : "#64748b";
}

function pageStatusText(data, s) {
  const notes = [];
  if (data.tiff_pages > 1) notes.push(`TIFF de ${data.tiff_pages} páginas: solo se usa la primera.`);
  if (data.is_blank_page) {
    notes.push("Página en blanco: no se endereza.");
  } else if (s.detector_info) {
    const d = s.detector_info;
    const decision = d.dividir ? `dividir al ${Number(d.x_pct).toFixed(1)} %` : "no dividir";
    notes.push(`Detector de páginas: ${decision}${d.revision_manual ? " · conviene revisarla" : ""} (${(d.motivos || [])[0] || ""})`);
  }
  return notes.join(" ");
}

// ---------------------------------------------------------------------------
// Peticiones al servidor
// ---------------------------------------------------------------------------
async function requestPreview(body, url = "/api/preview_image") {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ in_dir: pv.inDir, deep_analysis: pv.deepAnalysis, uniform_mode: pv.uniformMode, ...body })
  });
  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

function decodeImage(base64, type = "jpeg") {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("No se ha podido decodificar la imagen."));
    img.src = `data:image/${type};base64,${base64}`;
  });
}

function previewCacheKey(pageFile, s) {
  return JSON.stringify([pageFile, pv.deepAnalysis, s.rot, s.deskew, s.deskew_method, s.manual_angle, s.half_angles,
                         s.is_double, s.split_ratio, s.split_ratio_manual, s.pad_px, s.contrast, s.union && { ...s.union, antes: null }]);
}

function rememberPreview(key, data) {
  pv.previewCache.delete(key);
  pv.previewCache.set(key, data);
  // Limita el uso de memoria: las respuestas contienen JPEG en base64.
  while (pv.previewCache.size > 10) pv.previewCache.delete(pv.previewCache.keys().next().value);
}

// Pide la imagen de la página actual. Con `fastMode` llega reducida, para seguir a un control mientras se arrastra.
async function fetchPreviewBaseImage(fastMode = false) {
  if (keepMovingJoin()) return;
  // Cada petición invalida las respuestas anteriores, incluso si todavía hay una en vuelo y esta queda en cola.
  const revision = ++pv.previewRevision;
  if (pv.inFlight) {
    pv.pendingFast = (pv.pendingFast === false) ? false : fastMode;
    return;
  }
  pv.inFlight = true;
  const pageFile = pv.files[pv.idx];
  const s = currentSetting();
  const isCurrent = () => revision === pv.previewRevision;
  try {
    const cacheKey = previewCacheKey(pageFile, s);
    let data = fastMode ? null : pv.previewCache.get(cacheKey);
    if (!data) data = await requestPreview({ rel_path: pageFile, settings: s, fast_mode: fastMode });
    if (!fastMode) rememberPreview(cacheKey, data);
    if (!isCurrent()) return;
    const image = await decodeImage(data.image_b64);
    if (!isCurrent()) return;
    showLoadedPage(data, image, s);
  } catch (err) {
    console.error("Error en previsualización:", err);
    if (isCurrent()) {
      // Evita dejar una imagen anterior aparentando ser el resultado actual.
      clearLoadedPage();
      setPreviewStatus(`No se pudo cargar la previsualización: ${err.message}`, true);
      drawCanvasMessage("Error al cargar la previsualización", "#b91c1c");
    }
  } finally {
    pv.inFlight = false;
    if (pv.pendingFast !== null) {
      const nextFast = pv.pendingFast;
      pv.pendingFast = null;
      await fetchPreviewBaseImage(nextFast);
    }
  }
}

// Guarda en los ajustes de la página lo que ha decidido el modo automático.
function adoptDecision(data, s) {
  if (data.detector_info) s.detector_info = data.detector_info;
  if (s.is_double !== "auto") return;
  s.is_double = data.resolved_is_double;
  if (!s.is_double && !s.split_ratio_manual) s.split_ratio = Number(data.resolved_split_ratio);
  if (s === currentSetting()) pv.activeHalf = firstHalf(s);
}

function showLoadedPage(data, image, s) {
  const idx = pv.idx, analyzed = reviewReady(idx);
  adoptDecision(data, s);
  if (analyzed) revision.datos[idx].key = reviewKey(idx);
  if (!data.fast_mode) pv.autoBoxes = data.auto_boxes;
  pv.detectedAngles = data.detected_angles;
  pv.deskewReasons = data.deskew_reasons;
  pv.rotReason = data.rot_reason;
  pv.join = data.join;
  pv.zones = data.zones;
  pv.imgObj = image;
  pv.imgW = data.width;
  pv.imgH = data.height;
  pv.sourceW = data.source_width;
  syncPreviewControls();
  setPreviewStatus(pageStatusText(data, s));
  drawPreviewCanvas();
  if (!data.fast_mode) continueReview();
}

// ---------------------------------------------------------------------------
// Comparación con el escaneo original
// ---------------------------------------------------------------------------
function syncComparisonButton() {
  const button = document.getElementById("btnCompareOriginal");
  button.textContent = pv.showOriginal ? "Ver procesada" : "Ver original";
  button.disabled = pv.originalLoading;
}

async function toggleOriginalComparison() {
  if (!pv.imgObj || pv.originalLoading) return;
  if (!pv.showOriginal && !pv.originalImgObj && !(await loadOriginalImage())) return;
  pv.showOriginal = !pv.showOriginal;
  document.getElementById("pvCanvas").style.pointerEvents = pv.showOriginal ? "none" : "auto";
  setPreviewStatus(pv.showOriginal
    ? "Vista original · sin aplicar rotación, enderezado, división ni recorte."
    : "Mostrando el resultado procesado.");
  syncComparisonButton();
  drawPreviewCanvas();
}

async function loadOriginalImage() {
  const pageIdx = pv.idx;
  pv.originalLoading = true;
  syncComparisonButton();
  try {
    const data = await requestPreview({
      rel_path: pv.files[pageIdx], original_only: true, settings: { union: pv.settings[pageIdx].union },
    });
    const image = await decodeImage(data.image_b64);
    if (pageIdx !== pv.idx) return false;
    pv.originalImgObj = image;
    return true;
  } catch (err) {
    if (pageIdx === pv.idx) setPreviewStatus(`No se pudo cargar el original: ${err.message}`, true);
    return false;
  } finally {
    pv.originalLoading = false;
    syncComparisonButton();
  }
}

// ---------------------------------------------------------------------------
// Controles
// ---------------------------------------------------------------------------
const signedAngle = value => `${value >= 0 ? "+" : ""}${value.toFixed(1)}°`;

function syncPreviewControls() {
  const s = currentSetting();
  syncJoinControls();
  const byId = id => document.getElementById(id);
  Object.entries({ "Automática": "btnRotateAuto", "Sin rotación": "btnRotateNone", "90° horario": "btnRotateCW", "90° antihorario": "btnRotateCCW", "180°": "btnRotate180" })
    .forEach(([rotation, id]) => {
      byId(id).classList.toggle("active", s.rot === rotation);
      byId(id).setAttribute("aria-pressed", String(s.rot === rotation));
    });
  const rotReason = s.rot === "Automática" ? pv.rotReason : "";
  byId("lblRotReason").hidden = !rotReason;
  byId("lblRotReason").textContent = rotReason;
  byId("pvDeskew").checked = !!s.deskew;
  byId("pvDeskewMode").value = s.deskew_method;
  byId("pvContrast").value = s.contrast;
  byId("pvCropAuto").checked = !!s.crop;
  byId("pvDeepAnalysis").checked = pv.deepAnalysis;

  const zone = activeZone(s);
  byId("lblDetectedAngle").textContent = s.deskew ? signedAngle(Number(pv.detectedAngles[zone] || 0)) : "Desactivado";
  // El resumen se ve y las medidas van en la ayuda emergente.
  const reason = s.deskew ? (pv.deskewReasons[zone] || "") : "";
  const summary = reason.split(" (")[0];
  const reasonEl = byId("lblDeskewReason");
  reasonEl.hidden = !summary;
  reasonEl.textContent = summary && summary[0].toUpperCase() + summary.slice(1) + ".";
  reasonEl.title = reason;

  byId("btnModeDouble").classList.toggle("active", s.is_double === true);
  byId("btnModeSplit").classList.toggle("active", s.is_double === false);
  const pct = (Number(s.split_ratio) * 100).toFixed(1);
  byId("lblSplit").textContent = `${pct}%`;
  byId("sldSplit").value = pct;
  ["sldSplit", "btnSplitMinus", "btnSplitPlus", "btnSplitReset", "btnHalf1", "btnHalf2"]
    .forEach(id => { byId(id).disabled = !!s.is_double; });
  byId("btnHalf1").classList.toggle("active-cyan", !s.is_double && pv.activeHalf === firstHalf(s));
  byId("btnHalf2").classList.toggle("active-cyan", !s.is_double && pv.activeHalf !== firstHalf(s));

  const ang = getCurrentAngle(s);
  byId("sldAngle").value = ang.toFixed(1);
  byId("lblAngle").textContent = signedAngle(ang);
  byId("btnCrosshair").textContent = `Cruceta central: ${pv.crosshair ? "ON" : "OFF"}`;
  byId("btnCrosshair").className = `${pv.crosshair ? "btn-cyan" : "btn-light"} btn-sm`;
  byId("btnTwoClickMeasure").textContent = `Medir ángulo (2 clics): ${pv.twoClickActive ? "ON" : "OFF"}`;
  byId("btnTwoClickMeasure").className = `${pv.twoClickActive ? "btn-primary" : "btn-light"} btn-sm`;
}

async function updateCurrentSetting(key, val) {
  beginPageHistory();
  const s = currentSetting();
  s[key] = val;
  if (key === "deskew" && val && s.deskew_method === "none") {
    s.deskew_method = pv.defaultDeskewMethod !== "none" ? pv.defaultDeskewMethod : "legacy";
  }
  syncPreviewControls();
  // «crop» solo decide si se aplica el recorte automático: la imagen que devuelve el servidor es la misma.
  if (key === "crop") drawPreviewCanvas();
  else await fetchPreviewBaseImage(false);
}

function copyContrastToAll() {
  const value = currentSetting().contrast;
  const targets = pv.files.map((_, idx) => idx).filter(idx => pv.settings[idx].contrast !== value);
  targets.forEach(idx => {
    beginPageHistory(idx);
    pv.settings[idx].contrast = value;
  });
  setPreviewStatus(targets.length ? `Contraste aplicado a ${targets.length} página(s) más.` : "Todas las páginas tienen ya este contraste.");
}

function setDeskewMethod(method) {
  const s = currentSetting();
  if (s.deskew_method === method) return;
  beginPageHistory();
  s.deskew_method = method;
  s.deskew = method !== "none";
  syncPreviewControls();
  fetchPreviewBaseImage(false);
}

async function toggleDeepAnalysis(enabled) {
  pv.deepAnalysis = enabled;
  document.getElementById("deepAnalysis").checked = enabled;
  await fetchPreviewBaseImage(false);
}

async function reanalyzeCurrentPage() {
  beginPageHistory();
  const s = currentSetting();
  s.deskew = s.deskew_method !== "none";
  s.crop = true;
  s.manual_angle = 0.0;
  s.half_angles = {};
  syncPreviewControls();
  await fetchPreviewBaseImage(false);
}

async function setPageMode(isDouble) {
  const s = currentSetting();
  if (s.is_double === isDouble) return;
  beginPageHistory();
  s.is_double = isDouble;
  pv.measurePts = [];
  pv.activeHalf = firstHalf(s);
  syncPreviewControls();
  await fetchPreviewBaseImage(false);
}

function selectHalf(num) {
  const s = currentSetting();
  if (s.is_double) return;
  const first = firstHalf(s);
  pv.activeHalf = num === 1 ? first : (first === "left" ? "right" : "left");
  pv.measurePts = [];
  syncPreviewControls();
  drawPreviewCanvas();
}

// --- Ángulo ----------------------------------------------------------------
const clampAngle = ang => {
  const a = Math.max(-15, Math.min(15, Math.round(ang * 10) / 10));
  return Math.abs(a) < 0.05 ? 0 : a;
};

function getCurrentAngle(s) {
  return Number((s.is_double ? s.manual_angle : s.half_angles[pv.activeHalf]) || 0);
}

async function setManualAngle(ang, fastMode = false) {
  const s = currentSetting();
  if (!fastMode) beginPageHistory();
  if (s.is_double) s.manual_angle = clampAngle(ang);
  else s.half_angles[pv.activeHalf] = clampAngle(ang);
  syncPreviewControls();
  await fetchPreviewBaseImage(fastMode);
}

function stepAngle(delta) {
  setManualAngle(getCurrentAngle(currentSetting()) + delta);
}

function toggleCrosshair() {
  pv.crosshair = !pv.crosshair;
  syncPreviewControls();
  drawPreviewCanvas();
}

function setTwoClickMeasure(active) {
  pv.twoClickActive = active;
  pv.measurePts = [];
  pv.hoverPt = null;
  if (active && pv.joinMove) toggleJoinMove();
  if (active) setPreviewStatus("Clic 1/2: marca el primer punto de referencia en la imagen.");
  else if (pv.status.startsWith("Clic ")) setPreviewStatus("");
  syncPreviewControls();
  drawPreviewCanvas();
}

function computeCorrectionAngleFromTwoPoints(p1, p2) {
  const dx = p2[0] - p1[0];
  const dy = p2[1] - p1[1];
  if (Math.hypot(dx, dy) < 4) return null;
  let deg = (Math.abs(dx) >= Math.abs(dy) ? Math.atan2(dy, dx) : Math.atan2(-dx, dy)) * 180 / Math.PI;
  while (deg > 45) deg -= 90;
  while (deg < -45) deg += 90;
  return clampAngle(deg);
}

async function applyTwoClickMeasurement(p1, p2) {
  const deltaDeg = computeCorrectionAngleFromTwoPoints(p1, p2);
  setTwoClickMeasure(false);
  if (deltaDeg !== null) await setManualAngle(getCurrentAngle(currentSetting()) + deltaDeg);
}

function showKeyboardShortcuts() {
  alert(
    "ATAJOS DE TECLADO · CRG ScanWorks\n\n" +
    "← / →       Página anterior / siguiente\n" +
    "Inicio / Fin  Primera / última página\n" +
    "Ctrl + Z     Deshacer\n" +
    "Ctrl + Y     Rehacer\n" +
    "1 / 2        Seleccionar la primera / segunda página de lectura\n" +
    "R            Rotación 90° horaria\n" +
    "Mayús + R    Rotación 90° antihoraria\n" +
    "G            Ver todas las páginas\n" +
    "U            Unir con la página siguiente, o separarlas\n" +
    "Mayús + U    Unir con la página anterior\n" +
    "M            Mover con el ratón la página unida\n" +
    "D            Dar por buena y pasar a la siguiente dudosa\n" +
    "O            Alternar original / procesada\n" +
    "[ / ]        Ajustar ángulo − / + 0,1°\n" +
    "Mayús + [ ]  Ajustar ángulo − / + 0,5°\n" +
    "Ctrl + rueda Acercar / alejar zoom\n" +
    "Ctrl + + / − Acercar / alejar zoom\n" +
    "Ctrl + 0     Restablecer zoom al 100%\n" +
    "Mayús + arrastrar  Mover la vista con zoom\n" +
    "Esc          Cancelar medición de dos clics\n\n" +
    "Los atajos se desactivan al escribir en campos de texto."
  );
}
