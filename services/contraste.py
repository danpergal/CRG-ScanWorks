"""Contraste de una página, teniendo en cuenta el resto de su tomo para que no haya saltos entre páginas."""
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import numpy as np

from core.contrast import INTENSIDADES, curva_contraste, medir_tonos, referencia_tomo
from core.io_files import _imread_unicode, paginas_del_tomo
from services.cache import MAX_TONES_CACHE_ENTRIES, TONES_CACHE, cache_get, cache_set, file_signature
from services.rutas import path_key

_MUESTRAS = 7                 # páginas repartidas por el tomo con las que se calculan sus tonos habituales


def _tonos(ruta: str, img: Optional[np.ndarray] = None) -> Optional[dict]:
    """Tonos de un escaneo, o None si no se puede leer. Se recuerdan mientras el archivo no cambie."""
    clave = (path_key(ruta), file_signature(ruta))
    tonos = cache_get(TONES_CACHE, clave)
    if tonos is None:
        img = _imread_unicode(ruta) if img is None else img
        if img is None:
            return None
        tonos = medir_tonos(img)
        cache_set(TONES_CACHE, clave, tonos, MAX_TONES_CACHE_ENTRIES)
    return tonos


def curva_pagina(in_dir: str, rel_path: str, img: Optional[np.ndarray], intensidad: str) -> Optional[np.ndarray]:
    """Tabla de tonos para una página. La vista previa y la exportación usan esta misma función.
    Con `img` a None se lee el escaneo."""
    if intensidad not in INTENSIDADES:
        return None
    propios = _tonos(os.path.join(in_dir, rel_path), img)
    tomo = paginas_del_tomo(in_dir, rel_path)
    n = min(_MUESTRAS, len(tomo))
    # Se evitan los extremos, que suelen ser cubiertas.
    muestras = [os.path.join(in_dir, tomo[(2 * i + 1) * len(tomo) // (2 * n)]) for i in range(n)]
    with ThreadPoolExecutor(max_workers=2) as hilos:
        medidas = [m for m in hilos.map(_tonos, muestras) if m]
    if propios is None:
        return None
    return curva_contraste(propios, referencia_tomo(medidas), intensidad)
