import json
import mimetypes
import ntpath
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any, Dict, List, Optional, Union

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from core.io_files import _nombre_cbz, abrir_cabecera, list_image_files, paginas_tiff
from core.version import APP_VERSION
from services.checkpoint import (
    CHECKPOINT_SCHEMA,
    archive_checkpoint,
    checkpoint_path,
    source_fingerprints,
)
from services.export import comprobar_originales_a_salvo, destinos_exportacion, run_export_worker
from services.perfiles import eliminar_perfil, guardar_perfil, leer_perfiles, recordar_ultimos
from services.preview import render_join_layers, render_preview_image, render_review_image
from services.recursos import trabajadores
from services.rutas import is_within_dir, normalize_path, path_key

# Sin la documentación automática de la API: carga código de otra web y aquí no hace falta.
app = FastAPI(title="CRG ScanWorks", version=APP_VERSION, docs_url=None, redoc_url=None, openapi_url=None)

# Windows toma estos tipos del registro, donde otro programa puede haberlos cambiado; con un tipo equivocado el
# navegador no aplica los estilos.
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("text/javascript", ".js")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Seguridad del servidor local:
_HOSTS_LOCALES = {"127.0.0.1", "localhost", "::1"}


@app.middleware("http")
async def _seguridad_local(request, call_next):
    host = (request.headers.get("host") or "").strip().lower()
    host = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.rsplit(":", 1)[0]
    if host not in _HOSTS_LOCALES:
        return Response("Acceso no permitido.", status_code=403, media_type="text/plain")
    # Otra web abierta en el navegador no puede añadir esta cabecera, así que no puede usar la API.
    if request.url.path.startswith("/api/") and request.headers.get("x-splitter") != "1":
        return Response("Petición no permitida.", status_code=403, media_type="text/plain")
    respuesta = await call_next(request)
    respuesta.headers["Content-Security-Policy"] = "frame-ancestors 'none'"      # nadie puede incrustarla
    respuesta.headers["X-Frame-Options"] = "DENY"
    return respuesta


_LOCK = threading.Lock()
_PICK_FOLDER_LOCK = threading.Lock()
_CANCEL_EVENT = threading.Event()
_WORKER_THREAD: Optional[threading.Thread] = None
_SHUTDOWN_REQUESTED = False
_SHUTDOWN_WAITING = False

_JOB_STATE: Dict[str, Any] = {
    "running": False,
    "progress": 0.0,
    "status": "Listo.",
    "done": False,
    "error": None,
}


def _set_job(**cambios):
    with _LOCK:
        _JOB_STATE.update(cambios)


# ----------------------------------------------------------------------------
# Modelos API
# ----------------------------------------------------------------------------
class DirRequest(BaseModel):
    in_dir: str


class PickFolderRequest(BaseModel):
    initial_dir: str = ""
    allow_create: bool = False


class CreateFolderRequest(BaseModel):
    parent_dir: str
    folder_name: str


class PreviewRenderRequest(BaseModel):
    in_dir: str
    rel_path: str
    settings: Dict[str, Any] = {}
    fast_mode: bool = False
    deep_analysis: bool = True
    uniform_mode: str = "Desactivado"
    original_only: bool = False


class JoinLayersRequest(BaseModel):
    in_dir: str
    rel_path: str
    settings: Dict[str, Any]
    angle: float = Field(0.0, ge=-45, le=45)


class ProcessRequest(BaseModel):
    in_dir: str
    out_dir: str
    rot_mode: str
    oriental: bool
    default_is_double: Union[bool, str] = "auto"
    do_deskew: bool
    do_crop: bool
    deep_analysis: bool = True
    deskew_method: str = "legacy"
    uniform_mode: str
    contrast: str = "Desactivado"
    make_cbz: bool
    keep_jpgs: bool
    cbz_name: str
    pad_px: int
    jpeg_quality: int
    match_source_size: bool = False
    page_settings: Optional[Dict[str, Dict[str, Any]]] = None
    selected_files: Optional[List[str]] = None
    overwrite: bool = False
    start_new: bool = False


class ProfileSettings(BaseModel):
    """Ajustes de la pantalla principal que se guardan en un perfil."""
    model_config = ConfigDict(extra="ignore")
    rot_mode: str
    reading_dir: str
    default_mode: str
    uniform_mode: str
    contrast: str
    deskew_method: str
    do_crop: bool
    deep_analysis: bool
    make_cbz: bool
    keep_jpgs: bool
    pad_px: int
    jpeg_quality: int
    match_source_size: bool
    profile: Optional[str] = None


class SaveProfileRequest(BaseModel):
    name: str
    settings: ProfileSettings


class DeleteProfileRequest(BaseModel):
    name: str


class LastSettingsRequest(BaseModel):
    settings: ProfileSettings


class ResumeRequest(BaseModel):
    out_dir: str


# ----------------------------------------------------------------------------
# Endpoints FastAPI
# ----------------------------------------------------------------------------
_TK_PICK_FOLDER_SCRIPT = (
    "import json, sys\n"
    "payload = json.loads(sys.stdin.read())\n"
    "root = None\n"
    "try:\n"
    "    import tkinter as tk\n"
    "    from tkinter import filedialog\n"
    "    root = tk.Tk()\n"
    "    root.withdraw()\n"
    "    try:\n"
    "        root.attributes('-topmost', True)\n"
    "    except Exception:\n"
    "        pass\n"
    "    selected = filedialog.askdirectory(\n"
    "        initialdir=payload['init'],\n"
    "        title=payload['title'],\n"
    "        mustexist=payload['mustexist'],\n"
    "    )\n"
    "    print('RESULT:' + json.dumps({'path': selected or ''}, ensure_ascii=True), flush=True)\n"
    "except Exception as e:\n"
    "    print('RESULT:' + json.dumps({'path': '', 'error': str(e)}, ensure_ascii=True), flush=True)\n"
    "finally:\n"
    "    if root is not None:\n"
    "        try:\n"
    "            root.destroy()\n"
    "        except Exception:\n"
    "            pass\n"
)


def _resolve_initial_dir(candidate: str) -> str:
    cleaned = (candidate or "").strip()
    if cleaned:
        p = normalize_path(cleaned)
        if os.path.isdir(p):
            return p
        parent = os.path.dirname(p)
        if parent and os.path.isdir(parent):
            return parent
    return normalize_path("~")


def _run_tk_folder_dialog(init_dir: str, title: str, mustexist: bool) -> Dict[str, Any]:
    """Ejecuta Tkinter en el hilo principal de un subproceso aislado y siempre llama a destroy()."""
    payload = json.dumps(
        {"init": init_dir, "title": title, "mustexist": mustexist},
        ensure_ascii=True,
    )
    if getattr(sys, "frozen", False):
        root = None
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            selected = filedialog.askdirectory(initialdir=init_dir, title=title, mustexist=mustexist)
            return {"path": selected or ""}
        except Exception as e:
            return {"path": "", "error": str(e)}
        finally:
            if root is not None:
                try:
                    root.destroy()
                except Exception:
                    pass
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.run(
        [sys.executable, "-c", _TK_PICK_FOLDER_SCRIPT],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    for line in reversed((proc.stdout or "").splitlines()):
        if line.startswith("RESULT:"):
            return json.loads(line[7:])
    err_detail = (proc.stderr or "").strip() or f"Código de salida {proc.returncode}"
    return {"path": "", "error": err_detail}


@app.post("/api/pick_folder")
def api_pick_folder(req: PickFolderRequest):
    if not _PICK_FOLDER_LOCK.acquire(blocking=False):
        return {"path": "", "busy": True}
    try:
        init = _resolve_initial_dir(req.initial_dir)
        title = "Selecciona o crea carpeta de destino" if req.allow_create else "Selecciona carpeta de entrada"
        result = _run_tk_folder_dialog(init, title, mustexist=(not req.allow_create))
        selected = (result.get("path") or "").strip()
        if selected:
            selected = normalize_path(selected)
            if req.allow_create and not os.path.exists(selected):
                os.makedirs(selected, exist_ok=True)
            return {"path": selected}
        return result
    except Exception as e:
        return {"path": "", "error": str(e)}
    finally:
        _PICK_FOLDER_LOCK.release()


@app.post("/api/create_folder")
def api_create_folder(req: CreateFolderRequest):
    base = _resolve_initial_dir(req.parent_dir)
    name = (req.folder_name or "").strip()
    if not name or "\x00" in name:
        raise HTTPException(status_code=400, detail="Escribe un nombre válido para la carpeta.")
    if os.path.isabs(name) or ntpath.isabs(name) or ntpath.splitdrive(name)[0] or name.startswith(("/", "\\")):
        raise HTTPException(status_code=400, detail="No se permiten rutas absolutas al crear la carpeta.")
    raw_parts = [p for p in name.replace("\\", "/").split("/") if p != ""]
    if not raw_parts or any(p in (".", "..") for p in raw_parts):
        raise HTTPException(status_code=400, detail="El nombre de la carpeta no puede contener '.' ni '..'.")
    target = normalize_path(os.path.join(base, *raw_parts))
    if not is_within_dir(target, base, allow_same=False):
        raise HTTPException(status_code=400, detail="La carpeta debe crearse dentro de la carpeta base seleccionada.")
    try:
        os.makedirs(target, exist_ok=True)
        return {"path": target}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo crear la carpeta: {e}")


@app.post("/api/scan_files")
def api_scan_files(req: DirRequest):
    if not (req.in_dir or "").strip():
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de entrada válida.")
    in_dir = normalize_path(req.in_dir)
    if not os.path.isdir(in_dir):
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de entrada válida.")
    files = list_image_files(in_dir)
    return {"files": files, "count": len(files), "workers": trabajadores(in_dir, files)}


@app.post("/api/list_details")
def api_list_details(req: DirRequest):
    if not (req.in_dir or "").strip():
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de entrada válida.")
    in_dir = normalize_path(req.in_dir)
    if not os.path.isdir(in_dir):
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de entrada válida.")
    files = list_image_files(in_dir)
    items = []
    for rel_path in files:
        fpath = normalize_path(os.path.join(in_dir, rel_path))
        if not is_within_dir(fpath, in_dir, allow_same=False):
            continue
        try:
            with abrir_cabecera(fpath) as cab:
                w, h = cab.size
                try:
                    raw_orient = cab.getexif().get(274, 1)
                    # En los TIFF, Pillow ya da las medidas giradas.
                    if cab.format != "TIFF" and int(raw_orient) in (5, 6, 7, 8):
                        w, h = h, w
                except (TypeError, ValueError):
                    pass
            info = f"{w}x{h} · {os.path.getsize(fpath) // 1024} KB"
            if (paginas := paginas_tiff(fpath)) > 1:
                info += f" · TIFF de {paginas} páginas: solo se usa la primera"
        except Exception:
            info = "??"
        items.append({"file": rel_path, "info": info})
    return {"items": items, "count": len(items)}


@app.post("/api/join_layers")
def api_join_layers(req: JoinLayersRequest):
    return render_join_layers(req)


@app.post("/api/preview_image")
def api_preview_image(req: PreviewRenderRequest):
    return render_preview_image(req)


@app.get("/api/profiles")
def api_profiles():
    return leer_perfiles()


def _guardando(funcion, *args):
    try:
        return funcion(*args)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"No se pudieron guardar los perfiles: {e}")


@app.post("/api/profiles/save")
def api_save_profile(req: SaveProfileRequest):
    return _guardando(guardar_perfil, req.name, req.settings.model_dump(exclude={"profile"}))


@app.post("/api/profiles/delete")
def api_delete_profile(req: DeleteProfileRequest):
    return _guardando(eliminar_perfil, req.name)


@app.post("/api/profiles/last")
def api_last_settings(req: LastSettingsRequest):
    _guardando(recordar_ultimos, req.settings.model_dump())
    return {"ok": True}


@app.post("/api/review_image")
def api_review_image(req: PreviewRenderRequest):
    return render_review_image(req)


def _validate_selected_files(in_dir: str, selected: Optional[List[str]]) -> list[str]:
    in_dir = normalize_path(in_dir)
    all_files = list_image_files(in_dir)
    if selected is None:
        return all_files
    if not selected:
        return []
    known = set(all_files)
    cleaned = []
    for rel in selected:
        if not isinstance(rel, str) or not rel or "\x00" in rel or os.path.isabs(rel) or ntpath.isabs(rel) or ntpath.splitdrive(rel)[0]:
            raise HTTPException(status_code=400, detail="La selección contiene una ruta no válida.")
        norm = os.path.normpath(rel)
        if norm in (".", "..") or norm.startswith(".." + os.sep) or norm not in known:
            raise HTTPException(status_code=400, detail=f"La imagen seleccionada no pertenece a la carpeta: {rel}")
        if not is_within_dir(os.path.join(in_dir, norm), in_dir, allow_same=False):
            raise HTTPException(status_code=400, detail=f"La imagen seleccionada no pertenece a la carpeta: {rel}")
        if norm not in cleaned:
            cleaned.append(norm)
    parents = {os.path.dirname(f) for f in cleaned}
    if len(parents) > 1:
        raise HTTPException(status_code=400, detail="La selección individual debe contener imágenes de una misma carpeta.")
    chosen = set(cleaned)
    return [f for f in all_files if f in chosen]


def _on_export_worker_finish():
    global _WORKER_THREAD
    with _LOCK:
        if _WORKER_THREAD is threading.current_thread():
            _WORKER_THREAD = None
        if _JOB_STATE.get("running"):
            _JOB_STATE.update({"running": False, "done": True})


def _start_export_worker(req: ProcessRequest, resume_state: Optional[dict] = None):
    return run_export_worker(
        req,
        resume_state,
        cancel_event=_CANCEL_EVENT,
        set_job=_set_job,
        validate_selected_files=_validate_selected_files,
        on_finish=_on_export_worker_finish,
    )


def _es_salida_procesadas_predeterminada(in_dir: str, out_dir: str) -> bool:
    """Solo permite como subcarpeta de salida la carpeta Procesadas creada por la aplicación."""
    entrada = path_key(in_dir)
    salida = path_key(out_dir)
    return os.path.dirname(salida) == entrada and os.path.basename(salida).casefold() == "procesadas"


def _comprobar_salida(req: ProcessRequest, files: Optional[list] = None):
    """La salida solo puede estar dentro de la entrada cuando es su subcarpeta Procesadas predeterminada."""
    if is_within_dir(req.out_dir, req.in_dir, allow_same=True) and not _es_salida_procesadas_predeterminada(req.in_dir, req.out_dir):
        raise HTTPException(
            status_code=400,
            detail="La carpeta de salida no puede ser la de entrada ni estar dentro de ella, salvo la subcarpeta 'Procesadas'. Elige otra.",
        )
    files = files if files is not None else _validate_selected_files(req.in_dir, req.selected_files)
    destinos = destinos_exportacion(req, files)
    try:
        comprobar_originales_a_salvo(req, destinos)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if req.overwrite or not os.path.isdir(req.out_dir):
        return
    existentes = []
    for _archivos, carpeta, cbz in destinos:
        if os.path.isdir(carpeta):
            existentes += [
                os.path.relpath(os.path.join(carpeta, f), req.out_dir)
                for f in os.listdir(carpeta)
                if f.lower().endswith(".jpg")
            ]
        if cbz is not None and os.path.exists(os.path.join(req.out_dir, _nombre_cbz(cbz, carpeta))):
            existentes.append(_nombre_cbz(cbz, carpeta))
    if existentes:
        raise HTTPException(
            status_code=409,
            detail={
                "confirm": f"La carpeta de salida ya contiene {len(existentes)} archivo(s) que se pueden sobrescribir "
                f"({', '.join(sorted(existentes)[:3])}{'…' if len(existentes) > 3 else ''}). "
                "¿Continuar y sobrescribirlos?"
            },
        )


@app.post("/api/process")
def api_process(req: ProcessRequest):
    global _WORKER_THREAD
    if not (req.in_dir or "").strip() or not (req.out_dir or "").strip():
        raise HTTPException(status_code=400, detail="Selecciona carpetas válidas.")
    in_dir = normalize_path(req.in_dir)
    out_dir = normalize_path(req.out_dir)
    if not os.path.isdir(in_dir):
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de entrada válida.")
    if path_key(in_dir) == path_key(out_dir):
        raise HTTPException(status_code=400, detail="La carpeta de salida no puede ser la misma que la de entrada. Utiliza la subcarpeta 'Procesadas'.")
    req = req.model_copy(update={"in_dir": in_dir, "out_dir": out_dir})
    files = _validate_selected_files(req.in_dir, req.selected_files)
    if not files:
        raise HTTPException(status_code=400, detail="No hay imágenes seleccionadas para procesar.")
    cp_path = checkpoint_path(req.out_dir)
    with _LOCK:
        if _SHUTDOWN_REQUESTED:
            raise HTTPException(status_code=503, detail="El servidor se está cerrando. No se pueden iniciar nuevas exportaciones.")
        if _JOB_STATE["running"]:
            raise HTTPException(status_code=409, detail="Ya hay un proceso en ejecución.")
        if os.path.isfile(cp_path) and not req.start_new:
            raise HTTPException(
                status_code=409,
                detail={
                    "start_new_confirm": "Hay un trabajo interrumpido en esta carpeta de salida. ¿Quieres iniciar otro procesamiento? El punto de reanudación anterior se conservará archivado, pero dejará de aparecer como trabajo reanudable."
                },
            )
        _comprobar_salida(req, files)
        if os.path.isfile(cp_path):
            try:
                archive_checkpoint(cp_path)
            except OSError as e:
                raise HTTPException(status_code=500, detail=f"No se pudo conservar el trabajo interrumpido anterior: {e}")
        _CANCEL_EVENT.clear()
        _JOB_STATE.update({"running": True, "progress": 0.0, "status": "Iniciando...", "done": False, "error": None, "paused": False})
        worker = threading.Thread(target=_start_export_worker, args=(req, None), daemon=True)
        _WORKER_THREAD = worker
    worker.start()
    return {"started": True}


@app.post("/api/cancel")
def api_cancel():
    with _LOCK:
        if not _JOB_STATE.get("running"):
            return {"requested": False, "message": "No hay ningún proceso en ejecución."}
        _CANCEL_EVENT.set()
        _JOB_STATE["status"] = "Deteniendo al terminar la imagen actual…"
    return {"requested": True}


@app.get("/api/resume_info")
def api_resume_info(out_dir: str):
    if not (out_dir or "").strip():
        return {"available": False}
    norm_out = normalize_path(out_dir)
    cp_path = checkpoint_path(norm_out)
    if not os.path.isfile(cp_path):
        return {"available": False}
    try:
        with open(cp_path, "r", encoding="utf-8") as f:
            cp = json.load(f)
        cp_in = normalize_path(cp["in_dir"]) if (cp.get("in_dir") or "").strip() else ""
        cp_out = (cp.get("out_dir") or "").strip()
        valid = bool(cp_in) and os.path.isdir(cp_in) and bool(cp_out) and path_key(norm_out) == path_key(cp_out)
        if valid:
            valid = cp.get("fingerprints") == source_fingerprints(cp_in, cp.get("files", []))
        mismo_formato = cp.get("schema") == CHECKPOINT_SCHEMA
        with _LOCK:
            server_running = bool(_JOB_STATE.get("running"))
        available = cp.get("status") in ("paused", "running") and not server_running
        return {
            "available": available,
            "valid": bool(valid and mismo_formato),
            "message": "El trabajo interrumpido es de una versión anterior y no se puede reanudar. Inicia la exportación de nuevo." if not mismo_formato
            else "Trabajo interrumpido disponible." if valid else "Los originales han cambiado o las carpetas ya no coinciden.",
            "in_dir": cp_in or cp.get("in_dir"),
            "file_count": len(cp.get("files", [])),
        }
    except Exception as e:
        return {"available": False, "valid": False, "message": f"No se puede leer el punto de reanudación: {e}"}


@app.post("/api/resume")
def api_resume(req: ResumeRequest):
    global _WORKER_THREAD
    if not (req.out_dir or "").strip():
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de salida válida.")
    norm_out = normalize_path(req.out_dir)
    cp_path = checkpoint_path(norm_out)
    if not os.path.isfile(cp_path):
        raise HTTPException(status_code=404, detail="No hay ningún trabajo interrumpido en esa carpeta.")
    try:
        with open(cp_path, "r", encoding="utf-8") as f:
            cp = json.load(f)
        in_dir = normalize_path(cp["in_dir"]) if (cp.get("in_dir") or "").strip() else ""
        cp_out = (cp.get("out_dir") or "").strip()
        if cp.get("schema") != CHECKPOINT_SCHEMA:
            raise ValueError("El trabajo interrumpido es de una versión anterior y no se puede reanudar. Inicia la exportación de nuevo.")
        if cp.get("status") not in ("paused", "running"):
            raise ValueError("El punto de reanudación no está marcado como interrumpido.")
        if not cp_out or path_key(norm_out) != path_key(cp_out) or not in_dir or not os.path.isdir(in_dir):
            raise ValueError("Las carpetas originales ya no están disponibles.")
        if cp.get("fingerprints") != source_fingerprints(in_dir, cp.get("files", [])):
            raise ValueError("Los archivos originales han cambiado. No es seguro reanudar.")
        data = dict(cp["request"])
        data["in_dir"], data["out_dir"] = in_dir, norm_out
        process_req = ProcessRequest(**data)
    except Exception as e:
        raise HTTPException(status_code=409, detail=str(e))
    with _LOCK:
        if _SHUTDOWN_REQUESTED:
            raise HTTPException(status_code=503, detail="El servidor se está cerrando. No se puede reanudar ahora.")
        if _JOB_STATE["running"]:
            raise HTTPException(status_code=409, detail="Ya hay un proceso en ejecución.")
        _CANCEL_EVENT.clear()
        _JOB_STATE.update({"running": True, "progress": 0.0, "status": "Reanudando trabajo...", "done": False, "error": None, "paused": False})
        worker = threading.Thread(target=_start_export_worker, args=(process_req, cp), daemon=True)
        _WORKER_THREAD = worker
    worker.start()
    return {"started": True}


@app.get("/api/status")
def api_status():
    with _LOCK:
        return dict(_JOB_STATE)


_SERVIDOR = None


def _terminate_server_process():
    if _SERVIDOR is not None:
        _SERVIDOR.should_exit = True
        t = threading.Timer(5.0, lambda: os._exit(0))
        t.daemon = True
        t.start()
    else:
        os._exit(0)


def _shutdown_after_worker(worker: Optional[threading.Thread], timeout: float = 180.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _LOCK:
            still_running = bool(_JOB_STATE.get("running"))
            current_worker = _WORKER_THREAD
        w = current_worker or worker
        if not still_running and (w is None or not w.is_alive()):
            break
        if w is not None and w.is_alive():
            w.join(timeout=0.25)
        else:
            time.sleep(0.1)
    _terminate_server_process()


@app.post("/api/shutdown")
def api_shutdown():
    global _SHUTDOWN_REQUESTED, _SHUTDOWN_WAITING
    with _LOCK:
        _SHUTDOWN_REQUESTED = True
        worker = _WORKER_THREAD
        is_running = bool(_JOB_STATE.get("running")) or (worker is not None and worker.is_alive())
        if is_running:
            _CANCEL_EVENT.set()
            _JOB_STATE["status"] = "Deteniendo al terminar la imagen o CBZ actual para cerrar con seguridad…"
            if not _SHUTDOWN_WAITING:
                _SHUTDOWN_WAITING = True
                threading.Thread(target=_shutdown_after_worker, args=(worker,), daemon=True).start()
            return JSONResponse(
                status_code=202,
                content={
                    "ok": True,
                    "waiting": True,
                    "message": "Hay una exportación en curso. Se detendrá al terminar la imagen o CBZ actual, se guardará el punto de reanudación y el servidor se cerrará automáticamente.",
                },
            )
    t = threading.Timer(0.25, _terminate_server_process)
    t.daemon = True
    t.start()
    return {"ok": True, "waiting": False, "message": "Cerrando servidor local..."}


# ----------------------------------------------------------------------------
# Interfaz Web
# ----------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index():
    # La versión va en las direcciones de los .js y .css: así el navegador no usa los de una versión anterior.
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        return HTMLResponse(f.read().replace("__VERSION__", APP_VERSION), headers={"Cache-Control": "no-store"})


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


def _puerto_libre(desde: int = 8765, intentos: int = 30) -> int:
    for puerto in range(desde, desde + intentos):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prueba:
            try:
                prueba.bind(("127.0.0.1", puerto))
                return puerto
            except OSError:
                continue
    raise SystemExit("No hay ningún puerto libre entre %d y %d." % (desde, desde + intentos - 1))


if __name__ == "__main__":
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for salida in (sys.stdout, sys.stderr):              # una consola antigua puede no tener todos los caracteres
        salida.reconfigure(errors="replace")
    HOST = "127.0.0.1"
    PORT = _puerto_libre()
    print(f"CRG ScanWorks v{APP_VERSION} en http://{HOST}:{PORT}")
    threading.Timer(0.9, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    _SERVIDOR = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning"))
    _SERVIDOR.run()
    with _LOCK:
        _active_worker = _WORKER_THREAD
        if _active_worker is not None and _active_worker.is_alive():
            _CANCEL_EVENT.set()
    if _active_worker is not None and _active_worker.is_alive():
        _active_worker.join(timeout=30.0)
    os._exit(0)
