"""Pruebas de regresión. Ejecutar desde la carpeta de la aplicación:  python -m pytest tests"""
import hashlib
import os
import sys
import time
import zipfile

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import Manga_Splitter_Web as web  # noqa: E402
from core import spread  # noqa: E402
from core.io_files import agrupar_por_comic  # noqa: E402


def pagina(ruta, ancho=300, alto=420):
    img = np.full((alto, ancho, 3), 245, np.uint8)
    cv2.rectangle(img, (40, 50), (ancho - 40, alto - 50), (20, 20, 20), 3)
    cv2.circle(img, (ancho // 2, alto // 2), 60, (90, 60, 30), -1)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    ok, datos = cv2.imencode(".jpg", img)
    assert ok
    datos.tofile(ruta)


def peticion(entrada, salida, **cambios):
    base = dict(in_dir=str(entrada), out_dir=str(salida), rot_mode="Sin rotación", oriental=True,
                default_is_double="double", do_deskew=False, do_crop=False, uniform_mode="Desactivado",
                make_cbz=True, keep_jpgs=True, cbz_name="mi comic", pad_px=20, jpeg_quality=93)
    return {**base, **cambios}


def exportar(cliente, datos):
    r = cliente.post("/api/process", json=datos)
    assert r.status_code == 200, r.text
    limite = time.monotonic() + 60
    while time.monotonic() < limite:
        estado = cliente.get("/api/status").json()
        hilo = web._WORKER_THREAD
        if estado["done"] and (hilo is None or not hilo.is_alive()):
            assert not estado["error"], estado["error"]
            return estado
        time.sleep(0.02)
    pytest.fail("La exportación no ha terminado")


def huellas(carpeta):
    return {str(p.relative_to(carpeta)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in carpeta.rglob("*") if p.is_file()}


# --- Originales -------------------------------------------------------------
@pytest.mark.parametrize("modo", ["double", "split"])
@pytest.mark.parametrize("sobrescribir", [False, True])
def test_no_toca_los_originales(cliente, tmp_path, modo, sobrescribir):
    entrada = tmp_path / "Batman"
    for n in ("Batman-001.jpg", "Batman-002.jpg", "Superman-001.jpg"):
        pagina(str(entrada / n))
    antes = huellas(entrada)
    r = cliente.post("/api/process", json=peticion(entrada, tmp_path, default_is_double=modo,
                                                   overwrite=sobrescribir, keep_jpgs=False))
    if r.status_code == 200:
        while cliente.get("/api/status").json()["running"]:
            time.sleep(0.02)
    assert huellas(entrada) == antes
    assert r.status_code == 400
    assert "originales" in r.json()["detail"]


def test_procesadas_sigue_permitida(cliente, tmp_path):
    entrada = tmp_path / "Batman"
    for n in ("Batman-001.jpg", "Superman-001.jpg"):
        pagina(str(entrada / n))
    exportar(cliente, peticion(entrada, entrada / "Procesadas"))
    assert (entrada / "Procesadas" / "Batman.cbz").is_file()
    assert (entrada / "Procesadas" / "Superman.cbz").is_file()


# --- Ángulo -----------------------------------------------------------------
@pytest.mark.parametrize("auto,manual,activo,total", [
    (3.0, 0.5, True, 3.5), (3.0, 0.0, True, 3.0), (3.0, -3.0, True, 0.0), (3.0, 0.5, False, 0.5)])
def test_angulo_manual_se_suma(monkeypatch, cliente, tmp_path, auto, manual, activo, total):
    from services import medidas, preview
    girados = []

    def girar(img, ang):
        girados.append(round(ang, 4))
        return img

    monkeypatch.setattr(spread, "deskew_con_motivo", lambda *a, **k: (auto, ""))
    monkeypatch.setattr(spread, "apply_rotation_angle", girar)
    monkeypatch.setattr(medidas, "deskew_con_motivo", lambda *a, **k: (auto, ""))
    monkeypatch.setattr(preview, "apply_rotation_angle", girar)
    for doble in (True, False):
        ajustes = dict(rot="Sin rotación", deskew=activo, deskew_method="legacy", is_double=doble,
                       manual_angle=manual, half_angles={"left": manual, "right": manual}, split_ratio=0.5)
        partes = 1 if doble else 2
        girados.clear()
        spread._partes_pagina(np.zeros((40, 60, 3), np.uint8), ajustes, True, {})
        assert sum(girados) == pytest.approx(total * partes)          # exportación
        pagina(str(tmp_path / "a.jpg"))
        for rapido in (True, False):
            girados.clear()
            r = cliente.post("/api/preview_image", json=dict(
                in_dir=str(tmp_path), rel_path="a.jpg", settings=ajustes, fast_mode=rapido))
            assert r.status_code == 200
            assert sum(girados) == pytest.approx(total * partes)      # vista previa


# --- Agrupación -------------------------------------------------------------
def grupos(*archivos):
    return {n: [r for _i, r in lista] for n, lista in agrupar_por_comic(list(archivos))}


def test_portada_y_creditos_en_el_mismo_comic():
    assert grupos("001.jpg", "002.jpg", "creditos.jpg", "portada.jpg") == {
        "tomo": ["portada.jpg", "001.jpg", "002.jpg", "creditos.jpg"]}
    assert list(grupos("Batman-001.jpg", "Batman-002.jpg", "portada.jpg")) == ["Batman"]
    assert list(grupos("001.jpg", "002.jpg", "cover01.jpg", "back cover.jpg")) == ["tomo"]


def test_series_distintas_siguen_separadas():
    g = grupos("Batman-001.jpg", "Batman portada.jpg", "Superman-001.jpg", "Superman_cover.jpg")
    assert g == {"Batman": ["Batman portada.jpg", "Batman-001.jpg"],
                 "Superman": ["Superman_cover.jpg", "Superman-001.jpg"]}


def test_capitulos_homonimos_no_se_mezclan():
    assert grupos("Tomo1/Cap1/001.jpg", "Tomo2/Cap1/001.jpg", "Tomo2/Cap2/001.jpg") == {
        "Tomo1 - Cap1": ["Tomo1/Cap1/001.jpg"], "Tomo2 - Cap1": ["Tomo2/Cap1/001.jpg"],
        "Cap2": ["Tomo2/Cap2/001.jpg"]}


def test_nombres_de_grupo_unicos_e_indices_intactos():
    archivos = ["A - B/001.jpg", "A/B/001.jpg", "A/B-001.jpg", "c/x.jpg", "c/y.jpg"]
    res = agrupar_por_comic(archivos)
    nombres = [n.casefold() for n, _ in res]
    assert len(nombres) == len(set(nombres))
    assert sorted(p for _n, l in res for p in l) == list(enumerate(archivos))


def test_cbz_unico_con_portada_primero(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    for n in ("001.jpg", "002.jpg", "portada.jpg", "creditos.jpg"):
        pagina(str(entrada / n))
    exportar(cliente, peticion(entrada, salida))
    assert [p.name for p in salida.glob("*.cbz")] == ["mi comic.cbz"]
    with zipfile.ZipFile(salida / "mi comic.cbz") as z:
        nombres = z.namelist()
    assert nombres == ["000_portada.jpg", "001.jpg", "002.jpg", "zzz_creditos.jpg"]
    assert nombres == sorted(nombres)
    assert (salida / "portada.jpg").is_file()


# --- Reanudación ------------------------------------------------------------
def test_reanudar(cliente, tmp_path):
    import json
    entrada, salida = tmp_path / "in", tmp_path / "out"
    for n in ("001.jpg", "002.jpg"):
        pagina(str(entrada / n))
    req = web.ProcessRequest(**peticion(entrada, salida))
    web._CANCEL_EVENT.set()
    web._start_export_worker(req)
    cp = salida / ".manga_splitter_checkpoint.json"
    assert cliente.get("/api/resume_info", params={"out_dir": str(salida)}).json()["valid"]
    datos = json.loads(cp.read_text("utf-8"))
    cp.write_text(json.dumps({**datos, "schema": 1}), "utf-8")
    info = cliente.get("/api/resume_info", params={"out_dir": str(salida)}).json()
    assert not info["valid"] and "versión anterior" in info["message"]
    assert cliente.post("/api/resume", json={"out_dir": str(salida)}).status_code == 409
    cp.write_text(json.dumps(datos), "utf-8")
    assert cliente.post("/api/resume", json={"out_dir": str(salida)}).status_code == 200
    limite = time.monotonic() + 60
    while web._WORKER_THREAD is not None and time.monotonic() < limite:
        time.sleep(0.02)
    assert (salida / "mi comic.cbz").is_file()
