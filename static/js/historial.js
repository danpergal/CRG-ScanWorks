// Deshacer y rehacer por página, y borrador de los ajustes en el navegador.
const pvHistory = { undo: {}, redo: {}, edited: new Set(), limit: 100 };
const CLAVE_BORRADOR = "crg-scanworks-borrador";

const clonePageSetting = value => JSON.parse(JSON.stringify(value));
// Lo que averigua el detector no es un cambio del usuario.
const settingKey = s => JSON.stringify({ ...s, detector_info: null, reviewed: null });

function resetHistory() {
  pvHistory.undo = {};
  pvHistory.redo = {};
  pvHistory.edited.clear();
}

function historyStack(which, idx = pv.idx) {
  return (pvHistory[which][idx] ??= []);
}

// Guarda el estado de una página antes de cambiarla.
function beginPageHistory(idx = pv.idx) {
  const stack = historyStack("undo", idx);
  const previous = pv.settings[idx];
  pvHistory.edited.add(idx);
  scheduleDraft();
  if (stack.length && settingKey(stack[stack.length - 1]) === settingKey(previous)) return;
  stack.push(clonePageSetting(previous));
  if (stack.length > pvHistory.limit) stack.shift();
  pvHistory.redo[idx] = [];
  syncHistoryButtons();
}

function syncHistoryButtons() {
  document.getElementById("btnUndo").disabled = historyStack("undo").length === 0;
  document.getElementById("btnRedo").disabled = historyStack("redo").length === 0;
}

async function restoreHistory(which, other) {
  const source = historyStack(which);
  const current = settingKey(currentSetting());
  // Un gesto que terminó donde empezó no cuenta como paso.
  while (source.length && settingKey(source[source.length - 1]) === current) source.pop();
  if (source.length) {
    historyStack(other).push(clonePageSetting(currentSetting()));
    const restored = { ...source.pop(), reviewed: currentSetting().reviewed };
    const joined = !!currentSetting().union;
    pv.settings[pv.idx] = restored;
    pv.splitDrag = null;
    pv.measurePts = [];
    pv.activeHalf = firstHalf(restored);
    scheduleDraft();
    syncPreviewControls();
    syncHistoryButtons();
    drawGrid();
    // Al deshacer o rehacer una unión cambia también qué páginas hay.
    if (joined !== !!restored.union) await reloadCurrentPage(pv.idx);
    else await fetchPreviewBaseImage(false);
  }
  syncHistoryButtons();
}
function undoPageEdit() { return restoreHistory("undo", "redo"); }
function redoPageEdit() { return restoreHistory("redo", "undo"); }

// ---------------------------------------------------------------------------
// Borrador: si se cierra el editor o el navegador, los ajustes no se pierden
// ---------------------------------------------------------------------------
let draftTimer = null;

function scheduleDraft() {
  clearTimeout(draftTimer);
  draftTimer = setTimeout(saveDraft, 1000);
}

// Guarda los ajustes de las páginas modificadas de esta carpeta. Devuelve si hay algo guardado.
function saveDraft() {
  clearTimeout(draftTimer);
  if (!pvHistory.edited.size) return false;
  const pages = [...pvHistory.edited].map(idx => pv.settings[idx]);
  try {
    localStorage.setItem(CLAVE_BORRADOR, JSON.stringify({ dir: pv.inDir, pages }));
    return true;
  } catch (_) {
    return false;   // navegador sin almacenamiento: se trabaja igual, pero sin borrador
  }
}

function offerDraft() {
  let draft = null;
  try { draft = JSON.parse(localStorage.getItem(CLAVE_BORRADOR)); } catch (_) {}
  if (!draft || normalizedFolderPath(draft.dir) !== normalizedFolderPath(pv.inDir)) return;
  const position = new Map(pv.files.map((file, idx) => [file, idx]));
  const pages = (draft.pages || []).filter(s => s && position.has(s.file));
  if (!pages.length) return;
  if (!confirm(`Hay ajustes guardados de ${pages.length} página(s) de esta carpeta. ¿Quieres recuperarlos?\n\nSi eliges «Cancelar», se empieza de cero.`)) return;
  pages.forEach(s => {
    const idx = position.get(s.file);
    pv.settings[idx] = { ...pv.settings[idx], ...s };
    pvHistory.edited.add(idx);
  });
}

window.addEventListener("pagehide", () => {
  if (document.getElementById("pvModal").classList.contains("open")) saveDraft();
});
