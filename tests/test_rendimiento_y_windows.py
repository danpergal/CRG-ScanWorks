import ctypes
import os
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from core import io_files
from services import medidas, recursos
from tests.test_correcciones import exportar, peticion


def _escaneo(ruta):
    img = np.full((900, 640, 3), 60, np.uint8)
    img[40:860, 50:600] = 245
    for y in range(120, 800, 40):
        cv2.putText(img, "TEXTO DE PRUEBA", (90, y), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
    cv2.imwrite(str(ruta), img)


@pytest.mark.parametrize("nucleos, libre, esperado", [
    (4, 16 * 2**30, 4),
    (32, 64 * 2**30, recursos.MAX_TRABAJADORES),
    (8, 2 * 2**30, 2),
    (8, 100 * 2**20, 1),
    (8, None, 3),
    (None, 16 * 2**30, 2),
])
def test_trabajadores_segun_memoria_y_nucleos(monkeypatch, nucleos, libre, esperado):
    monkeypatch.setattr(recursos.os, "cpu_count", lambda: nucleos)
    monkeypatch.setattr(recursos, "memoria_disponible", lambda: libre)
    monkeypatch.setattr(recursos, "_pixeles_por_imagen", lambda *a: 30_000_000)
    assert recursos.trabajadores("", []) == esperado


def test_memoria_disponible_en_windows(monkeypatch):
    def rellenar(puntero):
        estado = puntero._obj
        assert estado.dwLength == ctypes.sizeof(estado) == 64        # tamaño de MEMORYSTATUSEX
        estado.ullAvailPhys = 5 * 2**30
        return 1

    monkeypatch.setattr(recursos.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=rellenar)),
                        raising=False)
    assert recursos.memoria_disponible() == 5 * 2**30


def test_lista_de_archivos_dice_cuantos_a_la_vez(cliente, tmp_path):
    _escaneo(tmp_path / "a.jpg")
    r = cliente.post("/api/scan_files", json={"in_dir": str(tmp_path)}).json()
    assert 1 <= r["workers"] <= recursos.MAX_TRABAJADORES


def test_exportar_no_repite_lo_medido_en_la_revision(cliente, tmp_path, monkeypatch):
    entrada = tmp_path / "in"
    entrada.mkdir()
    _escaneo(entrada / "a.jpg")
    medidas_hechas = []
    for nombre in ("deskew_con_motivo", "recorte_escaneo"):
        original = getattr(medidas, nombre)
        monkeypatch.setattr(medidas, nombre,
                            lambda *a, _o=original, _n=nombre, **k: medidas_hechas.append(_n) or _o(*a, **k))

    def procesar(salida):
        exportar(cliente, peticion(entrada, tmp_path / salida, do_deskew=True, do_crop=True, make_cbz=False))
        return [p.read_bytes() for p in sorted((tmp_path / salida).rglob("*.jpg"))]

    primera = procesar("uno")
    assert sorted(medidas_hechas) == ["deskew_con_motivo", "recorte_escaneo"]
    assert procesar("dos") == primera and len(primera) == 1
    assert len(medidas_hechas) == 2                                  # con memoria: no se mide otra vez

    _escaneo(entrada / "a.jpg")
    os.utime(entrada / "a.jpg", (1, 1))
    procesar("tres")
    assert len(medidas_hechas) == 4                                  # el archivo ha cambiado: se mide de nuevo


def test_reemplazar_espera_si_el_archivo_esta_ocupado(monkeypatch, tmp_path):
    real, intentos = os.replace, []

    def ocupado(origen, destino):
        intentos.append(1)
        if len(intentos) < 3:
            raise PermissionError("ocupado")
        real(origen, destino)

    monkeypatch.setattr(io_files.time, "sleep", lambda s: None)
    monkeypatch.setattr(io_files.os, "replace", ocupado)
    (tmp_path / "a").write_text("nuevo")
    (tmp_path / "b").write_text("viejo")
    io_files.reemplazar(str(tmp_path / "a"), str(tmp_path / "b"))
    assert (tmp_path / "b").read_text() == "nuevo" and len(intentos) == 3

    monkeypatch.setattr(io_files.os, "replace", lambda *a: (_ for _ in ()).throw(PermissionError("siempre")))
    with pytest.raises(PermissionError):
        io_files.reemplazar(str(tmp_path / "b"), str(tmp_path / "c"))


def test_arranque_de_windows_es_ascii_y_crlf():
    ruta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "iniciar_windows.bat")
    datos = open(ruta, "rb").read()
    datos.decode("ascii")
    assert datos.count(b"\n") == datos.count(b"\r\n") > 100


def test_tipos_de_archivo(cliente):
    assert cliente.get("/static/js/editor.js").headers["content-type"].startswith("text/javascript")
