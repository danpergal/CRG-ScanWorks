"""Pruebas del detector de páginas dobles, del enderezado por texto y del recorte."""
import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import crop, deskew  # noqa: E402
from core.spread import detect_spread_adaptive  # noqa: E402

LOMO = 900


def trazos(alto, ancho, semilla, densidad=1.0):
    """Dibujo sin márgenes: manchas y trazos al azar."""
    azar = np.random.default_rng(semilla)
    img = np.full((alto, ancho, 3), 235, np.uint8)
    for _ in range(int(densidad * alto * ancho / 6900)):
        x, y = int(azar.integers(0, ancho)), int(azar.integers(0, alto))
        dx, dy = int(azar.integers(-320, 320)), int(azar.integers(-90, 90))
        cv2.line(img, (x, y), (x + dx, y + dy), (int(azar.integers(0, 150)),) * 3, int(azar.integers(3, 22)))
    return img


def pagina(semilla):
    """Página de viñetas a sangre: el dibujo llega al lomo y las viñetas cambian de altura."""
    azar = np.random.default_rng(1000 + semilla)
    img = trazos(1300, LOMO, semilla, 0.6)
    for y in (int(azar.integers(250, 520)), int(azar.integers(720, 1050))):
        cv2.rectangle(img, (0, y), (LOMO, y + 40), (250, 250, 250), -1)
    globo = int(azar.integers(100, 1000))
    cv2.rectangle(img, (0, globo), (LOMO, globo + 180), (250, 250, 250), -1)
    return img


def libro(dibujo, pliegue=True, fondo=200):
    """Libro abierto sobre el fondo negro del escáner, con sombra en la página izquierda junto al lomo."""
    img = dibujo.astype(np.float32)
    if pliegue:
        img[:, LOMO - 60:LOMO] *= np.linspace(1.0, 0.72, 60)[None, :, None]
    h, w = img.shape[:2]
    escaneo = np.full((h + 60, w + fondo, 3), 12, np.uint8)
    escaneo[30:30 + h, :w] = img.astype(np.uint8)
    return escaneo


@pytest.mark.parametrize("semilla", range(6))
def test_localiza_el_lomo_sin_franja_blanca(semilla):
    img = libro(np.hstack([pagina(semilla), pagina(semilla + 50)]))
    r = detect_spread_adaptive(img)
    assert abs(r["lomo_estimado_pct"] / 100 * img.shape[1] - LOMO) <= 40      # dentro de la sombra del pliegue


def test_distingue_ilustraciones_de_paginas_independientes():
    """Los trazos al azar se parecen entre sí más que dos páginas reales, y a veces una pareja parece continua."""
    dobles = [detect_spread_adaptive(libro(trazos(1300, 2 * LOMO, s, 0.6))) for s in range(20)]
    sueltas = [detect_spread_adaptive(libro(np.hstack([pagina(s), pagina(s + 50)])))
               for s in range(20)]
    assert sum(r["tipo"] == "ilustracion_doble" and not r["dividir"] for r in dobles) >= 18
    assert sum(r["dividir"] for r in sueltas) >= 15


def test_pagina_blanca_enfrentada():
    img = libro(np.hstack([trazos(1300, LOMO, 6), np.full((1300, LOMO, 3), 240, np.uint8)]))
    r = detect_spread_adaptive(img)
    assert r["dividir"] and abs(r["x_px"] - LOMO) <= 6


def test_paginas_que_no_se_dividen():
    vertical = trazos(1300, LOMO, 7)
    assert not detect_spread_adaptive(vertical)["dividir"]
    # Una sola página vertical en un escaneo apaisado: el resto es fondo.
    assert not detect_spread_adaptive(libro(vertical, pliegue=False, fondo=900))["dividir"]
    # Página apaisada de cuatro viñetas con título: la canaleta central no es un lomo.
    tira = np.full((1200, 1700, 3), 245, np.uint8)
    cv2.putText(tira, "TITULO DE LA PAGINA", (150, 260), cv2.FONT_HERSHEY_SIMPLEX, 4.2, (0, 0, 0), 18)
    for x in range(60, 1600, 400):
        cv2.rectangle(tira, (x, 420), (x + 370, 1120), (40, 90, 160), -1)
    assert not detect_spread_adaptive(tira)["dividir"]


def rotulado(giro, lineas=8):
    img = np.full((1400, 1000, 3), 255, np.uint8)
    for i in range(lineas):
        cv2.putText(img, "HOLA QUE TAL ESTAMOS", (180, 250 + 70 * i), cv2.FONT_HERSHEY_DUPLEX, 1.5, (0, 0, 0), 3)
    m = cv2.getRotationMatrix2D((500, 700), -giro, 1.0)
    return cv2.warpAffine(img, m, (1000, 1400), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


@pytest.mark.parametrize("giro", [-5.0, -1.0, 0.0, 2.5])
def test_enderezado_por_texto(giro):
    assert deskew.deskew_con_motivo(rotulado(giro), "text", True)[0] == pytest.approx(giro, abs=0.2)


def test_pocas_lineas_o_texturas_no_giran():
    assert deskew.deskew_con_motivo(rotulado(4.0, lineas=2), "text", True)[0] == 0.0
    assert deskew.deskew_con_motivo(trazos(1300, 900, 8), "text", True)[0] == 0.0


def test_recorte_con_una_mano_en_el_fondo():
    img = np.full((1400, 1200, 3), 12, np.uint8)
    img[:, :900] = trazos(1400, 900, 9)
    cv2.ellipse(img, (1180, 700), (190, 130), 0, 0, 360, (90, 120, 160), -1)
    x1, _y1, x2, _y2 = crop.recorte_escaneo(img)
    assert x1 <= 6 and abs(x2 - 900) <= 10


def test_margen_enorme_se_conserva():
    img = np.full((1400, 1000, 3), 255, np.uint8)
    img[750:1340, 60:940] = 30
    _x1, y1, _x2, y2 = crop.recorte_escaneo(img)
    assert y1 == 0 and y2 < 1400


def test_no_recorta_media_ilustracion_doble():
    """Las páginas dobles no llevan página vecina aunque el libro tenga otras que sí."""
    def entrada(idx, ancho):
        perfil = np.full(231, -1.0, np.float32)
        perfil[650 - 550] = -30.0
        return {"idx": idx, "caja": (0, 0, ancho, 1000),
                "lomo": {"desde": 550, "hasta": 780, "lomo_derecha": True, "perfiles": {True: (0, perfil)}, "suelta": False}}
    entradas = [entrada(0, 720), entrada(2, 720), entrada(4, 720), entrada(6, 1400)]
    crop.quitar_paginas_vecinas(entradas)
    assert all(e["caja"][2] < 660 for e in entradas[:3])        # la tira vecina sí se quita
    assert entradas[3]["caja"][2] == 1400
