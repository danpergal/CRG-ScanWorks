// Vista de revisión: miniaturas de todas las páginas tal como saldrán, con las dudas del modo automático.
const DESVIO_TAMANO = 0.08;      // diferencia con el tamaño habitual del cómic a partir de la que se avisa
const PAGINAS_PARA_COMPARAR = 5;
const MAX_PETICIONES = 5;        // el navegador no pasa de 6 por servidor, y hace falta una libre para el editor

const revision = {
  datos: {},                     // respuesta del servidor para cada página, con la clave de ajustes con la que se pidió
  enCurso: new Set(),
  aLaVez: 1,                     // páginas que se analizan a la vez, según el equipo
  sesion: 0,                     // cambia al cerrar el editor: descarta lo que llegue después
  soloDudosas: false,
};

const gridOpen = () => document.getElementById("gridView").classList.contains("open");
const reviewKey = idx => {
  const s = pv.settings[idx];
  return JSON.stringify([previewCacheKey(pv.files[idx], s), s.crop, s.manual_crop_modes]);
};
const reviewReady = idx => revision.datos[idx]?.key === reviewKey(idx);

function resetReview(workers) {
  revision.aLaVez = Math.min(MAX_PETICIONES, workers);
  revision.sesion++;
  revision.datos = {};
  revision.enCurso.clear();
  revision.soloDudosas = false;
  document.getElementById("gridList").replaceChildren();
}

// ---------------------------------------------------------------------------
// Análisis de las páginas, una detrás de otra
// ---------------------------------------------------------------------------
function continueReview() {
  // Con el editor a la vista se va más despacio para que responda bien.
  const maximo = gridOpen() ? revision.aLaVez : 1;
  while (revision.enCurso.size < maximo) {
    const idx = pv.files.findIndex((_, i) => !isAbsorbed(i) && !revision.enCurso.has(i) && !reviewReady(i));
    if (idx < 0) break;
    analyzePage(idx);
  }
  drawGridSummary();
}

async function analyzePage(idx) {
  const sesion = revision.sesion;
  const key = reviewKey(idx);
  revision.enCurso.add(idx);
  let datos;
  try {
    datos = await requestPreview({ rel_path: pv.files[idx], settings: pv.settings[idx] }, "/api/review_image");
  } catch (err) {
    datos = { error: err.message, pages: [], doubts: [], comic: "" };
  }
  if (sesion !== revision.sesion) return;
  revision.enCurso.delete(idx);
  // Si se ha cambiado algo mientras tanto, la respuesta ya no vale y se vuelve a pedir.
  if (key === reviewKey(idx)) {
    if (!datos.error) adoptDecision(datos, pv.settings[idx]);
    revision.datos[idx] = { ...datos, key: reviewKey(idx) };
    drawGrid();
  }
  if (editorOpen()) continueReview();
}

// ---------------------------------------------------------------------------
// Dudas
// ---------------------------------------------------------------------------
const median = values => {
  const v = [...values].sort((a, b) => a - b), m = v.length >> 1;
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
};

// Medidas habituales de las páginas verticales y horizontales de cada cómic.
function usualSizes() {
  const grupos = {};
  Object.entries(revision.datos).forEach(([idx, d]) => isAbsorbed(Number(idx)) || d.is_blank_page || d.pages.forEach(p => {
    (grupos[`${d.comic}|${p.width > p.height}`] ??= []).push(p);
  }));
  return Object.fromEntries(Object.entries(grupos)
    .filter(([, paginas]) => paginas.length >= PAGINAS_PARA_COMPARAR)
    .map(([clave, paginas]) => [clave, { width: median(paginas.map(p => p.width)), height: median(paginas.map(p => p.height)) }]));
}

function pageDoubts(idx, sizes) {
  const d = revision.datos[idx];
  if (!d) return [];
  if (d.error) return [`No se puede leer: ${d.error}`];
  const dudas = [...d.doubts];
  const raras = d.is_blank_page ? [] : d.pages.filter(p => {
    const usual = p.auto_crop && sizes[`${d.comic}|${p.width > p.height}`];
    return usual && ["width", "height"].some(m => Math.abs(p[m] / usual[m] - 1) > DESVIO_TAMANO);
  });
  if (raras.length) {
    const p = raras[0], usual = sizes[`${d.comic}|${p.width > p.height}`];
    const parte = (m, nombre) => {
      const pct = Math.round((p[m] / usual[m] - 1) * 100);
      return Math.abs(pct) > DESVIO_TAMANO * 100 ? `${nombre} ${Math.abs(pct)} % ${pct > 0 ? "mayor" : "menor"}` : "";
    };
    const detalle = [parte("width", "ancho"), parte("height", "alto")].filter(Boolean).join(" y ");
    dudas.push(`Recorte: ${detalle || "tamaño distinto"} de lo habitual en este cómic.`);
  }
  return dudas;
}

const isDoubtful = (idx, sizes) => !isAbsorbed(idx) && !pv.settings[idx].reviewed && pageDoubts(idx, sizes).length > 0;

// ---------------------------------------------------------------------------
// Cuadrícula
// ---------------------------------------------------------------------------
function openGrid() {
  setTwoClickMeasure(false);
  document.getElementById("gridView").classList.add("open");
  drawGrid();
  continueReview();
  document.querySelector(`.grid-card[data-idx="${pv.idx}"]`)?.scrollIntoView({ block: "center" });
}

function closeGrid() {
  document.getElementById("gridView").classList.remove("open");
  syncReviewControls();
}

function openFromGrid(idx) {
  closeGrid();
  loadPreviewPage(idx);
}

function setGridFilter(soloDudosas) {
  revision.soloDudosas = soloDudosas;
  drawGrid();
}

function drawGrid() {
  if (!gridOpen()) {
    syncReviewControls();
    return;
  }
  const lista = document.getElementById("gridList");
  if (lista.children.length !== pv.files.length) {
    lista.replaceChildren(...pv.files.map((_, idx) => createCard(idx)));
  }
  const sizes = usualSizes();
  [...lista.children].forEach((card, idx) => updateCard(card, idx, sizes));
  drawGridSummary(sizes);
}

function createCard(idx) {
  const card = document.createElement("div");
  card.className = "grid-card";
  card.dataset.idx = idx;
  card.innerHTML = `
    <button type="button" class="grid-open"><span class="grid-thumbs"></span></button>
    <div class="grid-name"><strong>${idx + 1}</strong><span></span></div>
    <div class="grid-doubts"></div>
    <button type="button" class="btn-light btn-sm grid-join"></button>
    <label class="chk-label grid-check"><input type="checkbox" /> Revisada</label>`;
  const open = card.querySelector(".grid-open");
  open.setAttribute("aria-label", `Abrir la página ${idx + 1} en el editor`);
  open.addEventListener("click", () => openFromGrid(idx));
  card.querySelector(".grid-join").addEventListener("click", () => toggleJoin(idx));
  card.querySelector("input").addEventListener("change", ev => setReviewed(idx, ev.target.checked));
  return card;
}

function updateCard(card, idx, sizes) {
  const datos = revision.datos[idx];
  const { union } = pv.settings[idx];
  card.querySelector(".grid-name strong").textContent = union ? `${idx + 1}-${idx + 2}` : idx + 1;
  card.querySelector(".grid-name span").textContent = pv.files[idx] + (union ? ` + ${union.file}` : "");
  const join = card.querySelector(".grid-join");
  join.textContent = union ? "Separar" : "Unir con la siguiente";
  join.hidden = !union && !canJoin(idx);
  const thumbs = card.querySelector(".grid-thumbs");
  const imagen = datos ? datos.key : "";
  if (thumbs.dataset.key !== imagen) {
    thumbs.dataset.key = imagen;
    thumbs.replaceChildren(...(datos ? datos.pages : []).map(p => {
      const img = new Image();
      img.src = "data:image/jpeg;base64," + p.image_b64;
      img.alt = "";
      return img;
    }));
  }
  if (!datos) thumbs.textContent = "Pendiente…";
  else if (datos.error) thumbs.textContent = "No se puede leer";
  const pendiente = !reviewReady(idx);
  const dudas = pageDoubts(idx, sizes);
  const dudosa = isDoubtful(idx, sizes);
  card.classList.toggle("pending", pendiente);
  card.classList.toggle("doubtful", dudosa);
  card.hidden = isAbsorbed(idx) || (revision.soloDudosas && !dudosa);
  const texto = dudas.join("\n");
  const caja = card.querySelector(".grid-doubts");
  if (caja.textContent !== texto) caja.textContent = texto;
  card.querySelector(".grid-check").hidden = !dudas.length;
  card.querySelector("input").checked = !!pv.settings[idx].reviewed;
}

function drawGridSummary(sizes = usualSizes()) {
  const listas = pv.files.filter((_, idx) => isAbsorbed(idx) || reviewReady(idx)).length;
  const dudosas = pv.files.filter((_, idx) => isDoubtful(idx, sizes)).length;
  const falta = listas < pv.files.length;
  document.getElementById("gridStatus").textContent = falta
    ? `Analizando ${listas} de ${pv.files.length}…`
    : `${pv.files.length} imágenes analizadas.`;
  const todas = document.getElementById("btnGridAll"), solo = document.getElementById("btnGridDoubtful");
  todas.textContent = `Todas (${pv.files.length})`;
  solo.textContent = `Dudosas (${dudosas})`;
  todas.classList.toggle("active", !revision.soloDudosas);
  solo.classList.toggle("active", revision.soloDudosas);
  todas.setAttribute("aria-pressed", String(!revision.soloDudosas));
  solo.setAttribute("aria-pressed", String(revision.soloDudosas));
  const vacio = document.getElementById("gridEmpty");
  vacio.hidden = !revision.soloDudosas || dudosas > 0;
  vacio.textContent = falta ? "De momento no hay páginas dudosas." : "No quedan páginas dudosas.";
  syncReviewControls(sizes);
}

function setReviewed(idx, reviewed) {
  pv.settings[idx].reviewed = reviewed;
  pvHistory.edited.add(idx);
  scheduleDraft();
  drawGrid();
}

// ---------------------------------------------------------------------------
// Dentro del editor
// ---------------------------------------------------------------------------
function syncReviewControls(sizes = usualSizes()) {
  const dudas = pageDoubts(pv.idx, sizes);
  const caja = document.getElementById("pvDoubts");
  caja.hidden = !dudas.length;
  caja.textContent = dudas.join("\n");
  caja.classList.toggle("done", !!currentSetting()?.reviewed);
  const quedan = pv.files.filter((_, idx) => idx !== pv.idx && isDoubtful(idx, sizes)).length;
  document.getElementById("btnNextDoubt").textContent = dudas.length && !currentSetting().reviewed
    ? `Dar por buena y siguiente dudosa (${quedan})` : `Siguiente dudosa (${quedan})`;
}

// Da por revisada la página actual, si tenía dudas, y salta a la siguiente que las tenga.
function nextDoubtful() {
  const sizes = usualSizes();
  if (isDoubtful(pv.idx, sizes)) setReviewed(pv.idx, true);
  const n = pv.files.length;
  for (let paso = 1; paso < n; paso++) {
    const idx = (pv.idx + paso) % n;
    if (isDoubtful(idx, sizes)) {
      loadPreviewPage(idx);
      return;
    }
  }
  setPreviewStatus(pv.files.every((_, idx) => isAbsorbed(idx) || reviewReady(idx))
    ? "No quedan más páginas dudosas." : "No hay más dudosas por ahora: todavía se están analizando páginas.");
}
