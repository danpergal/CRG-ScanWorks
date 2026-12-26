"""Perfiles de ajustes y últimos ajustes usados. Se guardan en la carpeta de configuración del usuario, no en la de la
aplicación, para que sigan ahí al cambiar de versión."""
import contextlib
import json
import os
import sys
import threading

from core.version import APP_VERSION
from services.checkpoint import atomic_json

MAX_PERFILES = 50
_LOCK = threading.Lock()


def ruta_perfiles() -> str:
    casa = os.path.expanduser("~")
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.join(casa, "AppData", "Roaming")
    elif sys.platform == "darwin":
        base = os.path.join(casa, "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(casa, ".config")
    return os.path.join(base, "CRG ScanWorks", "perfiles.json")


def _leer() -> dict:
    ruta = ruta_perfiles()
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            datos = json.load(f)
        if isinstance(datos["perfiles"], dict) and isinstance(datos["ultimos"], (dict, type(None))):
            # Hasta la beta.5 «Igualar» era lo de fábrica: quien no lo eligió pasa a lo que ahora es de fábrica.
            if datos["ultimos"] and "version" not in datos and datos["ultimos"].get("uniform_mode") == "Igualar":
                del datos["ultimos"]["uniform_mode"]
            return datos
    except FileNotFoundError:
        return {"perfiles": {}, "ultimos": None}
    except (ValueError, KeyError, TypeError):
        pass
    # Dañado: se aparta en vez de sobrescribirlo, por si se puede recuperar a mano.
    with contextlib.suppress(OSError):
        os.replace(ruta, ruta + ".dañado")
    return {"perfiles": {}, "ultimos": None}


def leer_perfiles() -> dict:
    """{"perfiles": {nombre: ajustes}, "ultimos": ajustes o None}"""
    with _LOCK:
        return _leer()


def guardar_perfil(nombre: str, ajustes: dict) -> dict:
    nombre = " ".join(nombre.split())
    if not nombre or len(nombre) > 60:
        raise ValueError("El nombre del perfil debe tener entre 1 y 60 caracteres.")
    with _LOCK:
        datos = _leer()
        if nombre not in datos["perfiles"] and len(datos["perfiles"]) >= MAX_PERFILES:
            raise ValueError(f"Ya hay {MAX_PERFILES} perfiles. Elimina alguno antes de crear otro.")
        datos["perfiles"][nombre] = ajustes
        atomic_json(ruta_perfiles(), datos)
        return datos


def eliminar_perfil(nombre: str) -> dict:
    with _LOCK:
        datos = _leer()
        datos["perfiles"].pop(nombre, None)
        atomic_json(ruta_perfiles(), datos)
        return datos


def recordar_ultimos(ajustes: dict) -> None:
    with _LOCK:
        atomic_json(ruta_perfiles(), {**_leer(), "ultimos": ajustes, "version": APP_VERSION})
