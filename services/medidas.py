"""Enderezado y recorte automáticos con memoria: lo que mide la vista previa o la revisión no se repite al exportar.

La clave incluye la firma del archivo, así que un escaneo que cambia se vuelve a medir."""
from typing import Optional, Tuple

import numpy as np

from core.crop import recorte_escaneo
from core.deskew import deskew_con_motivo
from core.union import recorte_unida
from services.cache import (
    AUTO_BOX_CACHE,
    DESKEW_CACHE,
    MAX_AUTO_BOX_CACHE_ENTRIES,
    MAX_DESKEW_CACHE_ENTRIES,
    cache_get,
    cache_set,
    file_signature,
)
from services.rutas import path_key


def clave_zona(ruta: str, rot: str, clave: str, zona: np.ndarray, firma: Optional[tuple] = None) -> tuple:
    """Identifica una zona de un escaneo: la página entera o una de sus mitades."""
    return (path_key(ruta), firma or file_signature(ruta), rot, clave, zona.shape[1])


def angulo_automatico(zona: np.ndarray, clave: tuple, metodo: str, reforzado: bool) -> Tuple[float, str]:
    """(ángulo, motivo). Se mide siempre sobre la zona sin reducir."""
    clave = (*clave, metodo, reforzado)
    medido = cache_get(DESKEW_CACHE, clave)
    if medido is None:
        medido = deskew_con_motivo(zona, metodo, reforzado)
        cache_set(DESKEW_CACHE, clave, medido, MAX_DESKEW_CACHE_ENTRIES)
    return medido


def recorte_automatico(parte: np.ndarray, clave: tuple, angulo: float, margen: int,
                       union: Optional[dict] = None) -> Tuple[tuple, dict]:
    """(caja, bordes) de una zona ya girada `angulo` grados en total. `union` es el encaje, si son dos escaneos unidos:
    entonces los bordes van vacíos, porque no se comparan con los de las demás páginas."""
    clave = (*clave, round(angulo, 3), margen)
    medido = cache_get(AUTO_BOX_CACHE, clave)
    if medido is None:
        bordes: dict = {}
        caja = recorte_unida(parte, union, union["dx"], union["dy"], angulo, margen) if union else recorte_escaneo(parte, margen, bordes)
        medido = caja, bordes
        cache_set(AUTO_BOX_CACHE, clave, medido, MAX_AUTO_BOX_CACHE_ENTRIES)
    return medido
