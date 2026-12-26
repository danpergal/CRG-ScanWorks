"""Cuántas imágenes conviene procesar a la vez en este equipo."""
import contextlib
import ctypes
import os
import sys
from typing import Optional

from core.io_files import abrir_cabecera

MAX_TRABAJADORES = 6
_SIN_DATOS = 3                # si no se sabe la memoria libre
_COPIAS_IMAGEN = 6            # memoria máxima que usa cada imagen, en copias de sí misma sin comprimir (medido)
_PARTE_LIBRE = 0.6            # de la memoria libre, para no dejar sin ella al resto de programas


def memoria_disponible() -> Optional[int]:
    """Bytes de memoria que se pueden usar sin recurrir al disco. None si no se puede saber."""
    try:
        if sys.platform == "win32":
            class Estado(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32)] + [
                    (n, ctypes.c_uint64) for n in (
                        "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                        "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
            estado = Estado(dwLength=ctypes.sizeof(Estado))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(estado)):
                return None
            return int(estado.ullAvailPhys)
        with open("/proc/meminfo", "r", encoding="ascii") as f:
            for linea in f:
                if linea.startswith("MemAvailable:"):
                    return int(linea.split()[1]) * 1024
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _pixeles_por_imagen(in_dir: str, files: list) -> int:
    """Píxeles del escaneo más grande de una muestra; solo se leen las cabeceras."""
    mayor = 0
    for rel in files[::max(1, len(files) // 12)]:
        with contextlib.suppress(Exception), abrir_cabecera(os.path.join(in_dir, rel)) as cabecera:
            mayor = max(mayor, cabecera.width * cabecera.height)
    return mayor or 30_000_000


def trabajadores(in_dir: str, files: list) -> int:
    """Imágenes que conviene procesar a la vez, según su tamaño, los núcleos y la memoria libre."""
    nucleos = max(1, min(MAX_TRABAJADORES, os.cpu_count() or 2))
    libre = memoria_disponible()
    if libre is None:
        return min(nucleos, _SIN_DATOS)
    return max(1, min(nucleos, int(libre * _PARTE_LIBRE / (_pixeles_por_imagen(in_dir, files) * 3 * _COPIAS_IMAGEN))))
