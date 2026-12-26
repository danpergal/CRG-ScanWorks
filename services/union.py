"""Páginas dobles escaneadas en dos veces: carga los dos escaneos como si fueran uno.

`ajustes["union"]` de la primera página: {"file": segundo escaneo, "rots": [giro de cada uno], "derecha_primero": bool,
"fijo": bool, "dx": int, "dy": int}. El resto de la aplicación trabaja con la imagen ya unida como con un escaneo cualquiera.

`derecha_primero` sale del sentido de lectura. Si por ese orden no encajan y por el contrario sí, manda el dibujo, salvo
que el usuario haya fijado los lados (`fijo`)."""
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from core.crop import is_nearly_blank_page
from core.deskew import rotate_initial
from core.orientation import AUTOMATICA, SIN_GIRAR
from core.union import capas, medir_union, unir
from services.cache import (
    MAX_UNION_CACHE_ENTRIES,
    UNION_CACHE,
    cache_get,
    cache_set,
    cached_image,
    file_signature,
    remember_image,
)
from services.orientacion import resolver_giro
from services.rutas import path_key

AJUSTE_MANUAL_MAX = 2000
# Unir ocupa la memoria de varios escaneos: se hace de uno en uno.
_LOCK = threading.Lock()


def leer_union(ajustes: dict) -> Optional[dict]:
    """La unión de una página, con sus valores comprobados. None si no tiene."""
    datos = ajustes.get("union")
    if not isinstance(datos, dict) or not isinstance(datos.get("file"), str) or not datos["file"]:
        return None

    def entero(clave):
        valor = datos.get(clave)
        valor = int(valor) if isinstance(valor, (int, float)) and abs(valor) < 1e6 else 0
        return max(-AJUSTE_MANUAL_MAX, min(AJUSTE_MANUAL_MAX, valor))

    rots = datos.get("rots")
    rots = [str(r) for r in rots] if isinstance(rots, list) and len(rots) == 2 else [AUTOMATICA, AUTOMATICA]
    return {"file": datos["file"], "rots": rots, "derecha_primero": bool(datos.get("derecha_primero")),
            "fijo": bool(datos.get("fijo")),
            "dx": entero("dx"), "dy": entero("dy")}


def uniones_validas(files: List[str], por_archivo: Dict[str, dict]) -> Dict[str, str]:
    """{primera página: página que se le une}. Una página que ya está unida a otra no puede unir una tercera."""
    uniones: Dict[str, str] = {}
    posicion = {f: i for i, f in enumerate(files)}
    for rel in files:
        union = leer_union(por_archivo.get(rel) or {})
        if union and rel not in uniones.values() and posicion.get(union["file"], -1) > posicion[rel] \
                and union["file"] not in uniones.values():
            uniones[rel] = union["file"]
    return uniones


def _paginas(in_dir: str, rel_path: str, union: dict, leer: Callable[[str], Any]) -> Optional[list]:
    """Los dos escaneos, cada uno ya derecho. None si alguno no se puede leer."""
    paginas = []
    for rel, rot in zip((rel_path, union["file"]), union["rots"], strict=True):
        img = leer(os.path.join(in_dir, rel))
        if img is None:
            return None
        giro = {"rot": rot}
        resolver_giro(giro, in_dir, rel, img, rot == AUTOMATICA and is_nearly_blank_page(img))
        paginas.append(rotate_initial(img, giro["rot"]))
    return paginas


def cargar_union(in_dir: str, rel_path: str, union: dict, leer: Callable[[str], Any],
                 recordar: bool = False) -> Tuple[Optional[np.ndarray], Optional[tuple], dict]:
    """(imagen unida, firma, encaje). La imagen es None si falta alguno de los dos. El encaje dice si comparten una franja
    de dibujo ("solape") y si el primer escaneo ha quedado a la derecha ("derecha_primero")."""
    rutas = [os.path.join(in_dir, rel) for rel in (rel_path, union["file"])]
    firmas = [file_signature(ruta) for ruta in rutas]
    if None in firmas:
        return None, None, {}
    clave_medida = (*(path_key(r) for r in rutas), *firmas, *union["rots"], union["derecha_primero"], union["fijo"])
    firma = (*clave_medida[1:], union["dx"], union["dy"])
    medida = cache_get(UNION_CACHE, clave_medida)
    clave_imagen = f"{path_key(rutas[0])}|union"
    if medida is not None and recordar:
        guardada = cached_image(clave_imagen, firma)
        if guardada is not None:
            return guardada, firma, {**medida, "dx": union["dx"], "dy": union["dy"]}
    with _LOCK:
        paginas = _paginas(in_dir, rel_path, union, leer)
        if paginas is None:
            return None, None, {}
        if medida is None:
            derecha_primero = union["derecha_primero"]
            orden, contrario = (paginas[::-1], paginas) if derecha_primero else (paginas, paginas[::-1])
            medida = medir_union(*orden, solo_solape=not union["fijo"])
            if medida is None:
                medida = medir_union(*contrario, solo_solape=True)
                derecha_primero ^= medida is not None
            medida = medida or medir_union(*orden)
            medida["derecha_primero"] = derecha_primero
            cache_set(UNION_CACHE, clave_medida, medida, MAX_UNION_CACHE_ENTRIES)
        if medida["derecha_primero"]:
            paginas.reverse()
        imagen = unir(*paginas, medida, union["dx"], union["dy"])
    if recordar:
        remember_image(clave_imagen, firma, imagen)
    return imagen, firma, {**medida, "dx": union["dx"], "dy": union["dy"]}


def cargar_capas(in_dir: str, rel_path: str, union: dict, leer: Callable[[str], Any]) -> Optional[tuple]:
    """Las dos páginas de una unión por separado, como `core.union.capas`. None si alguna no se puede leer."""
    encaje = cargar_union(in_dir, rel_path, union, leer, recordar=True)[2]
    with _LOCK:
        paginas = _paginas(in_dir, rel_path, union, leer) if encaje else None
        if paginas is None:
            return None
        return capas(*(paginas[::-1] if encaje["derecha_primero"] else paginas), encaje, union["dx"], union["dy"])


def ajustes_union(ajustes: dict) -> dict:
    """Los dos escaneos ya se han girado antes de unirlos, así que «Automática» no tiene nada más que girar."""
    return {**ajustes, "rot": SIN_GIRAR if ajustes.get("rot") == AUTOMATICA else ajustes.get("rot", SIN_GIRAR)}
