"""Pruebas del recorte (hojas de debajo, cristal negro, página vecina) y del tamaño común."""
import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import crop  # noqa: E402
from tests.test_detectores import trazos  # noqa: E402

ALTO, ANCHO = 2000, 1500


def escaneo(papel, x, y, ancho=ANCHO, alto=ALTO, fondo=12):
    img = np.full((alto, ancho, 3), fondo, np.uint8)
    img[y:y + papel.shape[0], x:x + papel.shape[1]] = papel
    return img


def hoja(alto, ancho, semilla=3, tono=236):
    """Página con margen blanco y viñetas."""
    img = np.full((alto, ancho, 3), tono, np.uint8)
    dibujo = trazos(alto - 240, ancho - 240, semilla)
    img[120:-120, 120:-120] = dibujo
    return img


def test_hojas_de_debajo_no_son_la_pagina():
    """A la derecha asoman tres hojas del tomo, cada una con la sombra de su canto."""
    img = np.full((ALTO, ANCHO, 3), 12, np.uint8)
    for i, tono in ((3, 205), (2, 214), (1, 222)):
        img[60:1900, 40:1300 + 16 * i] = tono
        img[60:1900, 1300 + 16 * i - 3:1300 + 16 * i] = 150
    img[60:1900, 40:1300] = hoja(1840, 1260)
    img[60:1900, 1297:1300] = 160
    x1, y1, x2, y2 = crop.recorte_escaneo(img)
    assert 1285 <= x2 <= 1300
    assert abs(x1 - 40) <= 10 and abs(y1 - 60) <= 10 and abs(y2 - 1900) <= 10


def test_un_marco_impreso_no_es_el_canto_de_una_hoja():
    papel = np.full((1840, 1260, 3), 236, np.uint8)
    cv2.rectangle(papel, (50, 50), (1210, 1790), (15, 15, 15), 5)
    cv2.circle(papel, (630, 900), 300, (90, 90, 90), -1)
    x1, y1, x2, y2 = crop.recorte_escaneo(escaneo(papel, 40, 60))
    assert x1 <= 60 and y1 <= 80 and x2 >= 1280 and y2 >= 1880


@pytest.mark.parametrize("giro", [0.0, 0.5, -0.6])
def test_no_queda_cristal_negro(giro):
    img = escaneo(hoja(1700, 1200), 120, 150)
    m = cv2.getRotationMatrix2D((ANCHO / 2, ALTO / 2), giro, 1.0)
    img = cv2.warpAffine(img, m, (ANCHO, ALTO), borderValue=(12, 12, 12))
    x1, y1, x2, y2 = crop.recorte_escaneo(img)
    pagina = crop.rellenar_esquinas(img[y1:y2, x1:x2], 12)
    for borde in (pagina[:2], pagina[-2:], pagina[:, :2], pagina[:, -2:]):
        assert (borde.max(axis=2) < 40).mean() < 0.02
    assert x2 - x1 > 1160 and y2 - y1 > 1660


def test_el_dibujo_negro_a_sangre_no_se_recorta():
    papel = hoja(1840, 1260)
    papel[600:1300, :500] = 20
    x1, _y1, x2, _y2 = crop.recorte_escaneo(escaneo(papel, 40, 60))
    assert x1 <= 55 and x2 >= 1285


def test_tira_de_la_pagina_de_al_lado():
    """Página apaisada: el doblez del lomo se ve de arriba abajo y detrás asoma la otra página."""
    papel = np.full((1400, 1900, 3), (180, 190, 240), np.uint8)
    papel[200:1200, 100:1790] = trazos(1000, 1690, 5)
    papel[100:1300, 1860:] = trazos(1200, 40, 6)
    x = np.arange(1900)
    papel = (papel * (1 - 0.25 * np.exp(-((x - 1830) / 9.0) ** 2))[None, :, None]).astype(np.uint8)
    caja = crop.recorte_escaneo(escaneo(papel, 30, 40, 1930, 1480))
    assert abs(caja[2] - 1860) <= 12


def test_esquina_redondeada_se_rellena():
    pagina = np.full((1200, 900, 3), 235, np.uint8)
    cv2.fillPoly(pagina, [np.array([[899, 0], [899, 18], [881, 0]])], (12, 12, 12))
    limpia = crop.rellenar_esquinas(pagina, 12)
    assert limpia.min() > 200 and pagina.min() == 12               # no toca la original
    pagina[:400, :300] = 12                                         # dibujo negro que llega a la esquina
    assert (crop.rellenar_esquinas(pagina, 12)[:400, :300] == 12).all()


def test_tamanos_comunes_por_orientacion():
    tamanos = crop.tamanos_comunes([(1000, 1500), (1010, 1490), (990, 1510), (1500, 2600), (2000, 1500), (2020, 1480)])
    assert tamanos[False][1] == 1510                                # la pieza suelta no agranda las demás
    assert tamanos[True][0] > tamanos[True][1]


def test_ajustar_no_corta_nada():
    img = np.full((1000, 500, 3), 230, np.uint8)
    cv2.rectangle(img, (0, 0), (499, 999), (0, 0, 200), 6)
    igual = crop.ajustar_a_tamano(img, 700, 1000)
    assert igual.shape == (1000, 700, 3)
    rojo = np.argwhere((igual[:, :, 2] > 150) & (igual[:, :, 0] < 60))
    assert rojo[:, 1].min() == 100 and rojo[:, 1].max() == 599 and rojo[:, 0].min() == 0 and rojo[:, 0].max() == 999
    estirada = crop.ajustar_a_tamano(img, 510, 1000)
    assert estirada.shape == (1000, 510, 3) and estirada[500, 0, 2] > 150 and estirada[500, -1, 2] > 150


def test_devuelve_el_papel_que_se_quito_de_mas():
    def entrada(caja, margenes=()):
        return {"caja": caja, "bordes": {"papel": (0, 0, 1000, 1500), "margenes": set(margenes)}}
    entradas = [entrada((50, 50, 950, 1450)), entrada((50, 50, 950, 1450)), entrada((50, 250, 950, 1450), {"arriba"})]
    crop.completar_con_papel(entradas)
    assert entradas[2]["caja"] == (50, 50, 950, 1450)
