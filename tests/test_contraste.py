"""Ajuste de contraste. Ejecutar desde la carpeta de la aplicación:  python -m pytest tests"""
import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.contrast import aplicar_curva, curva_contraste, medir_tonos, referencia_tomo  # noqa: E402
from tests.test_correcciones import exportar, peticion  # noqa: E402


def escaneo(tinta=70, papel=240, color=False):
    img = np.full((900, 640, 3), papel, np.uint8)
    for y in range(80, 820, 60):
        cv2.rectangle(img, (60, y), (580, y + 22), (tinta,) * 3, -1)
    if color:
        cv2.circle(img, (320, 450), 170, (40, 90, 220), -1)
    ruido = np.random.default_rng(1).normal(0, 2, img.shape[:2])[..., None]
    return np.clip(img + ruido, 0, 255).astype(np.uint8)


def curva(img, intensidad, tomo=()):
    return curva_contraste(medir_tonos(img), referencia_tomo([medir_tonos(i) for i in tomo or (img,)]), intensidad)


def test_papel_blanco_y_tinta_negra():
    img = escaneo()
    salida = aplicar_curva(img, curva(img, "Fuerte"))
    assert np.median(salida[:60]) == 255 and np.median(salida[82:100, 70:570]) <= 5


def test_la_intensidad_va_de_menos_a_mas():
    img = escaneo()
    negros = [int(curva(img, i)[70]) for i in ("Suave", "Medio", "Fuerte")]
    assert 70 > negros[0] > negros[1] > negros[2]
    for i in ("Suave", "Medio", "Fuerte"):
        assert (np.diff(curva(img, i).astype(int)) >= 0).all()


def test_no_cambia_lo_que_ya_tiene_contraste():
    img = np.where(escaneo() > 150, 255, 0).astype(np.uint8)
    assert curva(img, "Medio") is None
    assert curva(escaneo(), "Desactivado") is None


def test_el_color_recibe_la_mitad_y_respeta_el_papel_de_color():
    gris, color = escaneo(), escaneo(color=True)
    assert medir_tonos(color)["color"] and not medir_tonos(gris)["color"]
    assert curva(gris, "Fuerte")[70] < curva(color, "Fuerte")[70] < 70
    rosa = escaneo(papel=200, color=True)
    assert curva(rosa, "Fuerte")[200] <= 200


def test_una_pagina_rara_sigue_a_su_tomo():
    normales = [escaneo() for _ in range(3)]
    rara = np.full((900, 640, 3), 165, np.uint8)      # ilustración gris: su tono claro no es el papel
    assert (curva(rara, "Medio", normales) == curva(normales[0], "Medio")).all()


@pytest.mark.parametrize("en_blanco", [False, True])
def test_vista_previa_y_exportacion_coinciden(cliente, tmp_path, en_blanco):
    entrada, salida = tmp_path / "entrada", tmp_path / "salida"
    entrada.mkdir()
    for n in (1, 2, 3):
        img = np.full((900, 640, 3), 240, np.uint8) if en_blanco and n == 2 else escaneo()
        cv2.imencode(".png", img)[1].tofile(str(entrada / f"Tomo {n:03}.png"))
    vista = cliente.post("/api/preview_image", json={
        "in_dir": str(entrada), "rel_path": "Tomo 002.png",
        "settings": {"is_double": True, "deskew": False, "contrast": "Medio"}}).json()
    import base64
    previa = cv2.imdecode(np.frombuffer(base64.b64decode(vista["image_b64"]), np.uint8), cv2.IMREAD_COLOR)
    exportar(cliente, peticion(entrada, salida, contrast="Medio", make_cbz=False))
    final = cv2.imdecode(np.fromfile(str(salida / "Tomo 002.jpg"), np.uint8), cv2.IMREAD_COLOR)
    assert np.abs(previa.astype(int) - final).mean() < 1.5
    assert np.median(final[:60]) >= 253
