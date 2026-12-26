// Pantalla principal: carpetas, selección de imágenes y exportación.
let rawListResults = [];
let selectedFiles = null;
let selectionInputDir = document.getElementById("inDir").value.trim();
let pollTimer = null;

function syncSelectionInputDir() {
  const current = document.getElementById("inDir").value.trim();
  if (current !== selectionInputDir) {
    selectionInputDir = current;
    selectedFiles = null;
    const summary = document.getElementById("selectionSummary");
    if (summary) summary.textContent = "Se procesará toda la carpeta.";
  }
}

function setBusy(busy) {
  ["btnList", "btnReview", "btnRun", "btnAuto"].forEach(id => { const el=document.getElementById(id); if(el) el.disabled = busy; });
  const cancel = document.getElementById("btnCancel");
  if (cancel && !busy) { cancel.style.display = "none"; cancel.disabled = false; cancel.textContent = "Detener procesamiento"; }
}

async function exitApp() {
  let jobRunning = false;
  try {
    const stRes = await fetch("/api/status", { cache: "no-store" });
    if (stRes.ok) {
      const st = await stRes.json();
      jobRunning = Boolean(st.running);
    }
  } catch (_) {}
  const msg = jobRunning
    ? "Hay una exportación en curso.\n\n¿Detenerla al terminar la imagen o CBZ actual (guardando el punto de reanudación) y cerrar la aplicación?"
    : "¿Cerrar la aplicación y detener el servidor local?";
  if (!confirm(msg)) return;
  let waiting = false;
  let bannerMsg = "La aplicación se ha cerrado limpiamente. Ya puedes cerrar esta pestaña del navegador.";
  try {
    const res = await fetch("/api/shutdown", { method: "POST" });
    if (res.ok) {
      const data = await res.json();
      waiting = Boolean(data.waiting);
      if (waiting && data.message) bannerMsg = data.message;
    }
  } catch (_) {}
  const banner = document.getElementById("shutdownBanner");
  const titleEl = banner.querySelector("h3");
  const textEl = banner.querySelector("p");
  if (waiting) {
    if (titleEl) titleEl.textContent = "Deteniendo exportación y cerrando…";
    if (textEl) textEl.textContent = bannerMsg;
    banner.classList.add("open");
    const pollClose = setInterval(async () => {
      try {
        const r = await fetch("/api/status", { cache: "no-store" });
        if (!r.ok) throw new Error("closed");
        const s = await r.json();
        if (s.status && textEl) textEl.textContent = s.status;
      } catch (_) {
        clearInterval(pollClose);
        if (titleEl) titleEl.textContent = "Servidor detenido";
        if (textEl) textEl.textContent = "La exportación se ha detenido de forma segura y el servidor se ha cerrado. Ya puedes cerrar esta pestaña.";
        setTimeout(() => { try { window.close(); } catch (_) {} }, 350);
      }
    }, 500);
  } else {
    if (titleEl) titleEl.textContent = "Servidor detenido";
    if (textEl) textEl.textContent = bannerMsg;
    banner.classList.add("open");
    setTimeout(() => {
      try { window.close(); } catch (_) {}
    }, 350);
  }
}

function normalizedFolderPath(value) {
  return (value || "").trim().replace(/[\\/]+$/, "").replace(/\\/g, "/").toLocaleLowerCase();
}

function defaultProcessedPath(inputPath) {
  const clean = (inputPath || "").trim().replace(/[\\/]+$/, "");
  if (!clean) return "";
  return clean + (clean.includes("\\") && !clean.includes("/") ? "\\" : "/") + "Procesadas";
}

function isAllowedProcessedOutput(inputPath, outputPath) {
  return normalizedFolderPath(defaultProcessedPath(inputPath)) === normalizedFolderPath(outputPath);
}

function syncCbzNameFromPath(pathStr) {
  if (!document.getElementById("cbzName").value.trim() && pathStr) {
    const parts = pathStr.replace(/[/\\]+$/, "").split(/[/\\]/);
    document.getElementById("cbzName").value = parts[parts.length - 1] || "";
  }
}

async function pickFolder(inputId) {
  const inVal = document.getElementById("inDir").value.trim();
  const outVal = document.getElementById("outDir").value.trim();
  const initDir = (inputId === "outDir") ? (outVal || inVal) : (inVal || outVal);

  const res = await fetch("/api/pick_folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      initial_dir: initDir,
      allow_create: inputId === "outDir"
    })
  });
  const data = await res.json();
  if (data.path) {
    document.getElementById(inputId).value = data.path;
    if (inputId === "inDir") {
      selectionInputDir = data.path;
      const outEl = document.getElementById("outDir");
      const previousDefault = defaultProcessedPath(inVal);
      if (!outVal || normalizedFolderPath(outVal) === normalizedFolderPath(previousDefault) || normalizedFolderPath(outVal) === normalizedFolderPath(inVal)) {
        outEl.value = defaultProcessedPath(data.path);
      }
      selectedFiles = null;
      document.getElementById("selectionSummary").textContent = "Se procesará toda la carpeta.";
      checkResumeAvailability();
    }
    if (inputId === "outDir") {
      syncCbzNameFromPath(data.path);
      checkResumeAvailability();
    }
  } else if (data.error) {
    alert("No se pudo abrir el selector de carpetas: " + data.error);
  }
}

async function createNewOutputFolder() {
  const inVal = document.getElementById("inDir").value.trim();
  const outVal = document.getElementById("outDir").value.trim();
  const baseDir = outVal || inVal;
  const promptText = baseDir
    ? `Crear carpeta nueva dentro de:\n${baseDir}\n\nNombre de la nueva carpeta:`
    : "Nombre de la nueva carpeta (se creará en tu carpeta personal):";

  const folderName = prompt(promptText, "Salida");
  if (!folderName || !folderName.trim()) return;

  try {
    const res = await fetch("/api/create_folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ parent_dir: baseDir, folder_name: folderName.trim() })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "No se pudo crear la carpeta.");
    if (data.path) {
      document.getElementById("outDir").value = data.path;
      syncCbzNameFromPath(data.path);
      checkResumeAvailability();
    }
  } catch (e) {
    alert(e.message);
  }
}

async function openListDialog() {
  syncSelectionInputDir();
  const inDir = document.getElementById("inDir").value.trim();
  if (!inDir) { alert("Selecciona una carpeta de entrada válida."); return; }
  setBusy(true);
  document.getElementById("statusLbl").textContent = "Listando imágenes...";
  try {
    const res = await fetch("/api/list_details", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ in_dir: inDir })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Error listando.");
    rawListResults = data.items || [];
    document.getElementById("listTitle").textContent = `Selecciona las imágenes que quieres procesar (${rawListResults.length})`;
    const chosen = selectedFiles === null ? new Set(rawListResults.map(it => it.file)) : new Set(selectedFiles);
    document.getElementById("listContent").innerHTML = rawListResults.map((it, i) =>
      `<label class="file-select-row"><input type="checkbox" class="file-select-check" data-index="${i}" onchange="updateSelectionCount()" ${chosen.has(it.file) ? "checked" : ""}><span>${escapeHtml(it.info)}</span><span>${escapeHtml(it.file)}</span></label>`
    ).join("");
    updateSelectionCount();
    document.getElementById("listModal").classList.add("open");
    document.getElementById("statusLbl").textContent = `Listadas ${rawListResults.length}.`;
  } catch (e) {
    alert(e.message);
    document.getElementById("statusLbl").textContent = "Error.";
  } finally {
    setBusy(false);
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
}

function updateSelectionCount() {
  const checks = [...document.querySelectorAll(".file-select-check")];
  const n = checks.filter(c => c.checked).length;
  const el = document.getElementById("selectionCount");
  if (el) el.textContent = `${n} de ${checks.length} seleccionadas`;
}

function setAllFiles(value) {
  document.querySelectorAll(".file-select-check").forEach(c => c.checked = value);
  updateSelectionCount();
}

function applyFileSelection() {
  const chosen = [...document.querySelectorAll(".file-select-check")]
    .filter(c => c.checked).map(c => rawListResults[Number(c.dataset.index)].file);
  if (!chosen.length) { alert("Selecciona al menos una imagen."); return; }
  const parentOf = file => file.replace(/\\/g, "/").split("/").slice(0, -1).join("/");
  if (new Set(chosen.map(parentOf)).size > 1 && chosen.length !== rawListResults.length) {
    alert("Para seleccionar imágenes individuales, todas deben pertenecer a una misma carpeta.");
    return;
  }
  selectedFiles = chosen.length === rawListResults.length ? null : chosen;
  const summary = document.getElementById("selectionSummary");
  summary.textContent = selectedFiles === null ? "Se procesará toda la carpeta." : `${chosen.length} de ${rawListResults.length} imágenes seleccionadas.`;
  closeListDialog();
}

function closeListDialog() {
  document.getElementById("listModal").classList.remove("open");
}

function copyList() {
  const txt = rawListResults.map(it => `${it.info}\t${it.file}`).join("\n");
  navigator.clipboard.writeText(txt);
}

function snapshotParams(forceAuto) {
  return {
    in_dir: document.getElementById("inDir").value.trim(),
    out_dir: document.getElementById("outDir").value.trim(),
    rot_mode: document.getElementById("rotMode").value,
    oriental: document.getElementById("readingDir").value === "oriental",
    default_is_double: document.getElementById("defaultMode").value,
    do_deskew: document.getElementById("deskewMode").value !== "none",
    do_crop: forceAuto ? true : document.getElementById("doCrop").checked,
    deep_analysis: document.getElementById("deepAnalysis").checked,
    deskew_method: document.getElementById("deskewMode").value,
    contrast: document.getElementById("contrastMode").value,
    uniform_mode: document.getElementById("uniformMode").value,
    make_cbz: document.getElementById("makeCbz").checked,
    keep_jpgs: document.getElementById("keepJpgs").checked,
    cbz_name: document.getElementById("cbzName").value,
    pad_px: Number(document.getElementById("cropPad").value),
    jpeg_quality: Number(document.getElementById("jpegQuality").value),
    match_source_size: document.getElementById("matchSourceSize").checked,
    selected_files: selectedFiles,
  };
}

async function startProcess(forceAuto, asGrid = false) {
  syncSelectionInputDir();
  const params = snapshotParams(forceAuto);
  if (!params.in_dir || !params.out_dir) {
    alert("Selecciona carpetas de entrada y salida válidas.");
    return;
  }
  if (normalizedFolderPath(params.in_dir) === normalizedFolderPath(params.out_dir)) {
    alert("La carpeta de salida no puede ser la misma que la de entrada. Utiliza la subcarpeta 'Procesadas'.");
    return;
  }
  const inputNorm = normalizedFolderPath(params.in_dir);
  const outputNorm = normalizedFolderPath(params.out_dir);
  if (outputNorm.startsWith(inputNorm + "/") && !isAllowedProcessedOutput(params.in_dir, params.out_dir)) {
    alert("La carpeta de salida no puede estar dentro de la entrada, salvo la subcarpeta 'Procesadas'.");
    return;
  }
  if (!forceAuto) {
    setBusy(true);
    document.getElementById("statusLbl").textContent = "Preparando previsualización...";
    try {
      const res = await fetch("/api/scan_files", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ in_dir: params.in_dir })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Error leyendo carpeta.");
      if (selectedFiles !== null) data.files = data.files.filter(f => selectedFiles.includes(f));
      if (!data.files || data.files.length === 0) {
        alert("No se encontraron imágenes seleccionadas.");
        setBusy(false);
        return;
      }
      openPreviewModal(params, data.files, asGrid, data.workers);
    } catch (e) {
      alert(e.message);
      setBusy(false);
    }
    return;
  }
  launchExport(params, null);
}

async function launchExport(params, pageSettings) {
  const cancelledText = pageSettings
    ? "Exportación cancelada. Los ajustes del editor están guardados: pulsa «Procesamiento manual» para recuperarlos."
    : "Exportación cancelada.";
  setBusy(true);
  document.getElementById("progressBar").style.width = "0%";
  document.getElementById("statusLbl").textContent = "Iniciando exportación...";
  try {
    const requestPayload = { ...params, page_settings: pageSettings };
    let res, data;
    // Puede ser necesario confirmar dos cosas independientes: archivar el trabajo
    // interrumpido y sobrescribir archivos que ya existen en la carpeta de salida.
    for (let attempt = 0; attempt < 4; attempt++) {
      res = await fetch("/api/process", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(requestPayload)
      });
      data = await res.json();
      if (res.ok) break;
      const detail = data.detail || {};
      if (res.status === 409 && detail.start_new_confirm) {
        if (!confirm(detail.start_new_confirm)) {
          setBusy(false);
          document.getElementById("statusLbl").textContent = cancelledText;
          return;
        }
        requestPayload.start_new = true;
        continue;
      }
      if (res.status === 409 && detail.confirm) {
        // Solo se sobrescriben archivos existentes si el usuario lo confirma.
        if (!confirm(detail.confirm)) {
          setBusy(false);
          document.getElementById("statusLbl").textContent = cancelledText;
          return;
        }
        requestPayload.overwrite = true;
        continue;
      }
      break;
    }
    if (!res || !res.ok) throw new Error((typeof data?.detail === "string" && data.detail) || "Error al iniciar.");
    followJob();
  } catch (e) {
    alert(e.message);
    setBusy(false);
  }
}

async function requestCancel() {
  const btn = document.getElementById("btnCancel");
  if (btn) { btn.disabled = true; btn.textContent = "Deteniendo…"; }
  try {
    await fetch("/api/cancel", { method: "POST" });
  } catch (e) { alert("No se pudo solicitar la detención: " + e.message); }
}

async function checkResumeAvailability() {
  const outDir = document.getElementById("outDir").value.trim();
  const btn = document.getElementById("btnResume");
  if (!outDir || !btn) return;
  try {
    const res = await fetch(`/api/resume_info?out_dir=${encodeURIComponent(outDir)}`);
    const info = await res.json();
    btn.style.display = info.available && info.valid ? "inline-flex" : "none";
    if (info.available && info.valid) { btn.dataset.tooltip = `Origen: ${info.in_dir} · ${info.file_count} imágenes`; btn.removeAttribute("title"); }
    if (info.available && !info.valid) alert(info.message || "No se puede reanudar el trabajo interrumpido.");
  } catch (_) { btn.style.display = "none"; }
}

async function resumeInterruptedJob() {
  const outDir = document.getElementById("outDir").value.trim();
  if (!outDir || !confirm("¿Reanudar el trabajo interrumpido? Se conservarán las imágenes ya exportadas.")) return;
  setBusy(true);
  try {
    const res = await fetch("/api/resume", { method:"POST", headers:{"Content-Type": "application/json"}, body:JSON.stringify({out_dir:outDir}) });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "No se pudo reanudar.");
    followJob();
  } catch (e) { setBusy(false); alert(e.message); }
}

// Muestra el avance y el botón de detener mientras dure el trabajo.
function followJob() {
  document.getElementById("btnCancel").style.display = "inline-flex";
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(pollJobStatus, 250);
}

// Si se recarga la página durante una exportación, vuelve a mostrar su progreso.
async function restoreRunningJob() {
  try {
    const res = await fetch("/api/status", { cache: "no-store" });
    if (!res.ok || !(await res.json()).running) return;
    setBusy(true);
    followJob();
    pollJobStatus();
  } catch (_) {}
}

async function pollJobStatus() {
  try {
    const res = await fetch("/api/status");
    const st = await res.json();
    document.getElementById("progressBar").style.width = `${Math.round((st.progress || 0) * 100)}%`;
    document.getElementById("statusLbl").textContent = st.status || "";
    if (st.done) {
      clearInterval(pollTimer);
      pollTimer = null;
      setBusy(false);
      if (st.error) alert("Error: " + st.error);
      else alert(st.status);
      checkResumeAvailability();
    }
  } catch (_) {}
}

document.addEventListener("DOMContentLoaded", () => {
  const out = document.getElementById("outDir");
  if (out) out.addEventListener("change", checkResumeAvailability);
  const input = document.getElementById("inDir");
  if (input) input.addEventListener("change", () => {
    selectedFiles = null;
    document.getElementById("selectionSummary").textContent = "Se procesará toda la carpeta.";
    const outEl = document.getElementById("outDir");
    const oldInput = input.dataset.previousPath || "";
    const outValue = outEl.value.trim();
    if (!outValue || normalizedFolderPath(outValue) === normalizedFolderPath(defaultProcessedPath(oldInput)) || normalizedFolderPath(outValue) === normalizedFolderPath(oldInput)) {
      outEl.value = defaultProcessedPath(input.value);
    }
    input.dataset.previousPath = input.value.trim();
    checkResumeAvailability();
  });
  checkResumeAvailability();
  restoreRunningJob();
});
