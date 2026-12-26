import os
import threading
from collections import OrderedDict
from typing import Any, Optional, Tuple

import numpy as np

from core.io_files import _imread_unicode
from services.recursos import memoria_disponible
from services.rutas import path_key

# Escaneos abiertos hace poco. En un equipo con poca memoria se guardan menos.
MAX_CACHE_BYTES = min(400 * 1024 * 1024, (memoria_disponible() or 2 ** 32) // 8)
MAX_DESKEW_CACHE_ENTRIES = 2048
MAX_AUTO_BOX_CACHE_ENTRIES = 2048
MAX_ORIENTATION_CACHE_ENTRIES = 4096
MAX_TONES_CACHE_ENTRIES = 4096
MAX_UNION_CACHE_ENTRIES = 256

_CACHE_LOCK = threading.Lock()
_IMG_CACHE: "OrderedDict[str, Tuple[tuple, np.ndarray]]" = OrderedDict()
DESKEW_CACHE: "OrderedDict[tuple, tuple[float, str]]" = OrderedDict()
AUTO_BOX_CACHE: "OrderedDict[tuple, tuple]" = OrderedDict()
ORIENTATION_CACHE: "OrderedDict[tuple, tuple]" = OrderedDict()
TONES_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
UNION_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()


def file_signature(full_path: str) -> Optional[Tuple[int, int, int]]:
    try:
        st = os.stat(full_path)
    except OSError:
        return None
    return (int(st.st_size), int(st.st_mtime_ns), int(getattr(st, "st_ino", 0)))


def cache_get(cache: OrderedDict, key: tuple):
    with _CACHE_LOCK:
        if key not in cache:
            return None
        cache.move_to_end(key)
        return cache[key]


def cache_set(cache: OrderedDict, key: tuple, value: Any, max_entries: int) -> None:
    with _CACHE_LOCK:
        if key in cache:
            cache.move_to_end(key)
        cache[key] = value
        while len(cache) > max_entries:
            cache.popitem(last=False)


def cached_image(key: str, sig: tuple) -> Optional[np.ndarray]:
    """Imagen guardada con esa firma. Si la firma es otra, se descarta."""
    with _CACHE_LOCK:
        entry = _IMG_CACHE.get(key)
        if entry is not None and entry[0] == sig:
            _IMG_CACHE.move_to_end(key)
            return entry[1]
        _IMG_CACHE.pop(key, None)
        return None


def remember_image(key: str, sig: tuple, img: np.ndarray) -> None:
    """Guarda una imagen y olvida las más antiguas para no pasar de MAX_CACHE_BYTES."""
    if img.nbytes > MAX_CACHE_BYTES:
        return
    with _CACHE_LOCK:
        _IMG_CACHE.pop(key, None)
        total = sum(x[1].nbytes for x in _IMG_CACHE.values())
        while _IMG_CACHE and total + img.nbytes > MAX_CACHE_BYTES:
            total -= _IMG_CACHE.popitem(last=False)[1][1].nbytes
        _IMG_CACHE[key] = (sig, img)


def get_cached_image_with_sig(full_path: str) -> Tuple[Optional[np.ndarray], Optional[Tuple[int, int, int]]]:
    key = path_key(full_path)
    sig = file_signature(full_path)
    if sig is None:
        with _CACHE_LOCK:
            _IMG_CACHE.pop(key, None)
        return None, None
    img = cached_image(key, sig)
    if img is not None:
        return img, sig
    img = _imread_unicode(full_path)
    if img is None:
        return None, None
    post_sig = file_signature(full_path)
    if post_sig == sig:
        remember_image(key, sig, img)
    return img, (post_sig or sig)
