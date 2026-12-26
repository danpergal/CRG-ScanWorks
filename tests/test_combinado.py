"""Pruebas del enderezado combinado."""
import os
import sys

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import Manga_Splitter_Web as web  # noqa: E402
from core import deskew  # noqa: E402
from services.cache import DESKEW_CACHE  # noqa: E402


def comic(giro=0.0):
    """Página con marcos de viñeta, inclinada `giro` grados."""
    img = np.full((1500, 1000, 3), 255, np.uint8)
    for x1, y1, x2, y2 in ((90, 90, 470, 500), (500, 90, 910, 500), (90, 540, 910, 960), (90, 1000, 910, 1400)):
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 0), 5)
    m = cv2.getRotationMatrix2D((500, 750), -giro, 1.0)
    return cv2.warpAffine(img, m, (1000, 1500), borderValue=(255, 255, 255))


@pytest.mark.parametrize("giro", [-6.0, -1.5, 0.0, 0.6, 3.0])
def test_recupera_la_inclinacion(giro):
    assert deskew.deskew_con_motivo(comic(giro), "combined", True)[0] == pytest.approx(giro, abs=0.2)


@pytest.mark.parametrize("senales,esperado", [
    ({}, 0.0),
    # Una viñeta inclinada engaña a la vez a las rectas y a la proyección.
    ({"horizontales": (-7.5, 0.9), "proyección": (-7.5, 0.6)}, 0.0),
    # El borde del papel ya no decide solo.
    ({"borde": (4.0, 0.8)}, 0.0),
    ({"borde": (4.0, 0.8), "horizontales": (0.0, 1.0), "verticales": (0.0, 1.0)}, 0.0),
    ({"horizontales": (3.0, 1.0), "verticales": (3.1, 1.0), "borde": (0.0, 0.8)}, 3.05),
    # Dos parejas con apoyo parecido: no se corrige.
    ({"horizontales": (5.0, 1.0), "borde": (5.0, 0.8), "verticales": (1.5, 1.0), "texto": (1.5, 0.5)}, 0.0),
    ({"horizontales": (0.1, 1.0), "verticales": (0.1, 1.0)}, 0.0),
])
def test_votacion(senales, esperado):
    angulo, motivo = deskew._decidir_giro(senales)
    assert angulo == pytest.approx(esperado, abs=0.01)
    assert motivo


def test_paginas_sin_referencias():
    for img in (np.full((900, 600, 3), 255, np.uint8), np.zeros((10, 10, 3), np.uint8)):
        assert deskew.deskew_con_motivo(img, "combined", True)[0] == 0.0


@pytest.mark.parametrize("doble", [True, False])
def test_vista_previa_igual_que_exportacion_y_con_motivo(tmp_path, doble):
    img = comic(2.0) if doble else np.hstack([comic(2.0), comic(-1.5)])
    img = cv2.resize(img, None, fx=1.6, fy=1.6)
    cv2.imwrite(str(tmp_path / "a.png"), img)
    ajustes = dict(rot="Sin rotación", deskew=True, deskew_method="combined", is_double=doble, split_ratio=0.5)
    corte = img.shape[1] // 2
    zonas = {"full": img} if doble else {"left": img[:, :corte], "right": img[:, corte:]}
    for rapido in (True, False):
        DESKEW_CACHE.clear()
        r = TestClient(web.app, base_url="http://127.0.0.1", headers={"X-Splitter": "1"}).post("/api/preview_image", json=dict(
            in_dir=str(tmp_path), rel_path="a.png", settings=ajustes, fast_mode=rapido))
        assert r.status_code == 200
        for clave, zona in zonas.items():
            esperado = deskew.deskew_con_motivo(zona, "combined", True)[0]
            assert r.json()["detected_angles"][clave] == esperado != 0
            assert "coinciden" in r.json()["deskew_reasons"][clave]
