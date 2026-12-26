"""Rotación inicial «Automática»: la decide el texto de la página y, si no tiene, las páginas de al lado."""
import os
from typing import Optional, Tuple

import numpy as np

from core.io_files import _imread_unicode, paginas_del_tomo
from core.orientation import AUTOMATICA, SIN_GIRAR, detectar_orientacion
from services.cache import MAX_ORIENTATION_CACHE_ENTRIES, ORIENTATION_CACHE, cache_get, cache_set, file_signature
from services.rutas import path_key

# Páginas que se miran a cada lado hasta encontrar una cuya posición se conozca.
_ALCANCE_VECINAS = 4
_DIFERENCIA_MAXIMA = 0.05     # las vecinas solo sirven de guía si el escaneo mide casi lo mismo


def _por_su_texto(ruta: str, img: Optional[np.ndarray] = None) -> Tuple[Optional[str], int, tuple]:
    """(giro o None, líneas que lo respaldan, medidas del escaneo). Se recuerda mientras el archivo no cambie."""
    clave = (path_key(ruta), file_signature(ruta))
    guardado = cache_get(ORIENTATION_CACHE, clave)
    if guardado is None:
        if img is None:
            img = _imread_unicode(ruta)
        guardado = (None, 0, (0, 0)) if img is None else (*detectar_orientacion(img), img.shape[:2])
        cache_set(ORIENTATION_CACHE, clave, guardado, MAX_ORIENTATION_CACHE_ENTRIES)
    return guardado


def _por_sus_vecinas(in_dir: str, rel_path: str, medidas: tuple) -> Optional[str]:
    """Giro de las páginas de al lado, si las hay a los dos lados y coinciden. Así una ilustración sin texto sigue a
    su tomo, pero una portada escaneada aparte no."""
    rutas = paginas_del_tomo(in_dir, rel_path)
    pos = rutas.index(rel_path)
    giros = []
    for lado in (rutas[max(0, pos - _ALCANCE_VECINAS):pos][::-1], rutas[pos + 1:pos + 1 + _ALCANCE_VECINAS]):
        for vecina in lado:
            giro, _lineas, otras = _por_su_texto(os.path.join(in_dir, vecina))
            if giro and all(abs(a - b) <= _DIFERENCIA_MAXIMA * a for a, b in zip(medidas, otras)):
                giros.append(giro)
                break
    return giros[0] if len(giros) == 2 and giros[0] == giros[1] else None


def resolver_giro(ajustes: dict, in_dir: str, rel_path: str, img: np.ndarray, en_blanco: bool) -> Tuple[str, bool]:
    """Sustituye la rotación «Automática» de `ajustes` por un giro concreto. Devuelve (motivo, si conviene revisarlo);
    el motivo es "" si no era automática. La vista previa y la exportación usan esta misma función."""
    if ajustes["rot"] != AUTOMATICA:
        return "", False
    ajustes["rot"] = SIN_GIRAR
    if en_blanco:
        return "Página en blanco: no se gira.", False
    giro, lineas, medidas = _por_su_texto(os.path.join(in_dir, rel_path), img)
    if giro:
        ajustes["rot"] = giro
        return f"{_descripcion(giro)}: lo indican {lineas} líneas de texto.", False
    giro = _por_sus_vecinas(in_dir, rel_path, medidas)
    if giro:
        ajustes["rot"] = giro
        return f"{_descripcion(giro)}, como las páginas de al lado: esta no tiene texto suficiente.", False
    return "Sin texto suficiente para saber la posición: se deja como está. Conviene revisarla.", True


def _descripcion(giro: str) -> str:
    return "Ya está derecha" if giro == SIN_GIRAR else f"Girada {giro}"
