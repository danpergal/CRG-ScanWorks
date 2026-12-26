// Perfiles de la pantalla principal: guardar los ajustes con un nombre y recordar los últimos usados.
// Las carpetas, la selección de imágenes y el nombre del CBZ no forman parte de un perfil.
const CONTROLES_PERFIL = {
  rot_mode: "rotMode", reading_dir: "readingDir", default_mode: "defaultMode", uniform_mode: "uniformMode",
  contrast: "contrastMode", deskew_method: "deskewMode", do_crop: "doCrop", deep_analysis: "deepAnalysis",
  make_cbz: "makeCbz", keep_jpgs: "keepJpgs", pad_px: "cropPad", jpeg_quality: "jpegQuality",
  match_source_size: "matchSourceSize",
};
const DE_FABRICA = "De fábrica";

const perfiles = { fabrica: null, guardados: {}, activo: DE_FABRICA, espera: null };

function leerAjustes() {
  return Object.fromEntries(Object.entries(CONTROLES_PERFIL).map(([clave, id]) => {
    const el = document.getElementById(id);
    return [clave, el.type === "checkbox" ? el.checked : el.type === "range" ? Number(el.value) : el.value];
  }));
}

// Un perfil de otra versión puede no tener algún ajuste, o traer una opción que ya no existe: se deja el de fábrica.
function ponerAjustes(ajustes) {
  Object.entries(CONTROLES_PERFIL).forEach(([clave, id]) => {
    const el = document.getElementById(id);
    const valor = ajustes[clave] ?? perfiles.fabrica[clave];
    if (el.type === "checkbox") {
      el.checked = !!valor;
    } else {
      el.value = valor;
      if (el.tagName === "SELECT" && el.selectedIndex < 0) el.value = perfiles.fabrica[clave];
      el.dispatchEvent(new Event("input"));    // actualiza el número que acompaña a los controles deslizantes
    }
  });
}

const ajustesDe = nombre => nombre === DE_FABRICA ? perfiles.fabrica : perfiles.guardados[nombre];

function iguales(a, b) {
  return Object.keys(CONTROLES_PERFIL).every(clave => (a[clave] ?? perfiles.fabrica[clave]) === (b[clave] ?? perfiles.fabrica[clave]));
}

function pintarPerfiles() {
  const lista = document.getElementById("profileSelect");
  const modificado = !iguales(leerAjustes(), ajustesDe(perfiles.activo));
  const nombres = Object.keys(perfiles.guardados).sort((a, b) => a.localeCompare(b, "es", { numeric: true }));
  lista.replaceChildren(...[DE_FABRICA, ...nombres].map(nombre => {
    const texto = nombre + (modificado && nombre === perfiles.activo ? " (modificado)" : "");
    return new Option(texto, nombre, false, nombre === perfiles.activo);
  }));
  document.getElementById("btnDeleteProfile").disabled = perfiles.activo === DE_FABRICA;
  document.getElementById("btnRestoreProfile").disabled = !modificado;
}

function aplicarPerfil(nombre) {
  perfiles.activo = nombre;
  ponerAjustes(ajustesDe(nombre));
  recordarAjustes();
}

// Guarda los ajustes actuales como «últimos usados» y actualiza la lista.
function recordarAjustes() {
  pintarPerfiles();
  clearTimeout(perfiles.espera);
  perfiles.espera = setTimeout(() => {
    pedirPerfiles("last", { settings: { ...leerAjustes(), profile: perfiles.activo } }).catch(() => {});
  }, 400);
}

async function pedirPerfiles(accion, cuerpo) {
  const res = await fetch(`/api/profiles/${accion}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo),
  });
  const datos = await res.json();
  if (!res.ok) throw new Error(typeof datos.detail === "string" ? datos.detail : "No se pudo guardar el perfil.");
  return datos;
}

async function guardarPerfil() {
  const propuesto = perfiles.activo === DE_FABRICA ? "" : perfiles.activo;
  const nombre = (prompt("Nombre del perfil:", propuesto) || "").trim().replace(/\s+/g, " ");
  if (!nombre) return;
  if (nombre.toLocaleLowerCase() === DE_FABRICA.toLocaleLowerCase()) {
    alert(`«${DE_FABRICA}» está reservado. Elige otro nombre.`);
    return;
  }
  if (Object.hasOwn(perfiles.guardados, nombre) && !confirm(`Ya existe el perfil «${nombre}». ¿Sustituirlo por los ajustes actuales?`)) return;
  try {
    perfiles.guardados = (await pedirPerfiles("save", { name: nombre, settings: leerAjustes() })).perfiles;
    perfiles.activo = nombre;
    recordarAjustes();
  } catch (e) {
    alert(e.message);
  }
}

async function eliminarPerfil() {
  if (!confirm(`¿Eliminar el perfil «${perfiles.activo}»? Los ajustes de la pantalla no cambian.`)) return;
  try {
    perfiles.guardados = (await pedirPerfiles("delete", { name: perfiles.activo })).perfiles;
    perfiles.activo = DE_FABRICA;
    recordarAjustes();
  } catch (e) {
    alert(e.message);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  // El navegador puede conservar valores al recargar: los de fábrica se leen del HTML original.
  Object.values(CONTROLES_PERFIL).forEach(id => {
    const el = document.getElementById(id);
    if (el.type === "checkbox") el.checked = el.defaultChecked;
    else if (el.tagName === "SELECT") el.value = [...el.options].find(o => o.defaultSelected).value;
    else el.value = el.defaultValue;
  });
  perfiles.fabrica = leerAjustes();
  Object.values(CONTROLES_PERFIL).forEach(id => document.getElementById(id).addEventListener("change", recordarAjustes));
  try {
    const res = await fetch("/api/profiles", { cache: "no-store" });
    if (res.ok) {
      const datos = await res.json();
      perfiles.guardados = datos.perfiles;
      if (datos.ultimos) {
        if (ajustesDe(datos.ultimos.profile)) perfiles.activo = datos.ultimos.profile;
        ponerAjustes(datos.ultimos);
      }
    }
  } catch (_) {}
  pintarPerfiles();
});
