import datetime
import json
import os
from typing import Dict, List

from core.io_files import reemplazar
from services.rutas import normalize_path


# Cambia cuando cambian las reglas de recorte, tamaño o agrupación: reanudar un trabajo empezado con otras
# mezclaría páginas hechas de dos maneras.
CHECKPOINT_SCHEMA = 4


def checkpoint_path(out_dir: str) -> str:
    return os.path.join(normalize_path(out_dir), ".manga_splitter_checkpoint.json")


def archive_checkpoint(path: str) -> str:
    """Aparta un checkpoint anterior sin destruirlo ni confundirlo con el nuevo trabajo."""
    archive_dir = os.path.join(os.path.dirname(path), ".manga_splitter_checkpoint_archive")
    os.makedirs(archive_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    target = os.path.join(archive_dir, f"checkpoint_{stamp}.json")
    reemplazar(path, target)
    return target


def atomic_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    reemplazar(tmp, path)


def source_fingerprints(in_dir: str, files: List[str]) -> Dict[str, dict]:
    result = {}
    for rel in files:
        st = os.stat(os.path.join(in_dir, rel))
        result[rel] = {
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "ctime_ns": getattr(st, "st_ctime_ns", 0),
            "ino": getattr(st, "st_ino", 0),
        }
    return result


def save_checkpoint(path: str, checkpoint: dict) -> None:
    checkpoint["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    atomic_json(path, checkpoint)
