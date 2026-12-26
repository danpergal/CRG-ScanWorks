"""Rotación inicial automática. Ejecutar desde la carpeta de la aplicación:  python -m pytest tests"""
import os
import sys

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.deskew import rotate_initial  # noqa: E402
from core.orientation import detectar_orientacion  # noqa: E402
from services import orientacion  # noqa: E402
from tests.test_correcciones import exportar, peticion  # noqa: E402

TEXTO = ["¡POR FIN HEMOS LLEGADO!", "NO SÉ QUÉ DECIRTE,", "PERO TENEMOS PRISA.", "¿VIENES CON NOSOTROS?",
         "EL TREN SALE A LAS SEIS", "Y NO VA A ESPERAR."]
# Giro que se aplica al escaneo y giro que lo corrige.
GIROS = {"Sin rotación": "Sin rotación", "90° horario": "90° antihorario", "180°": "180°",
         "90° antihorario": "90° horario"}


def pagina(con_texto=True):
    img = Image.new("RGB", (900, 1280), (250, 250, 250))
    dibujo = ImageDraw.Draw(img)
    dibujo.rectangle((60, 60, 840, 1220), outline=(20, 20, 20), width=5)
    dibujo.ellipse((250, 700, 650, 1100), fill=(90, 60, 30))
    if con_texto:
        for i, linea in enumerate(TEXTO):
            dibujo.text((150, 140 + 60 * i), linea, fill=(10, 10, 10), font=ImageFont.load_default(38))
    return np.array(img)[:, :, ::-1].copy()


def guardar(ruta, img):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    cv2.imencode(".png", img)[1].tofile(ruta)


@pytest.mark.parametrize("puesto, corrige", GIROS.items())
def test_pone_derecha_la_pagina(puesto, corrige):
    giro, lineas = detectar_orientacion(rotate_initial(pagina(), puesto))
    assert giro == corrige and lineas >= 3


def test_sin_texto_no_decide():
    assert detectar_orientacion(pagina(con_texto=False)) == (None, 0)


def resolver(carpeta, nombre, img):
    ajustes = {"rot": "Automática"}
    motivo, dudoso = orientacion.resolver_giro(ajustes, str(carpeta), nombre, img, False)
    assert dudoso == ("Conviene revisarla" in motivo)
    return ajustes, motivo


def test_sin_texto_sigue_a_las_dos_vecinas(tmp_path):
    muda = rotate_initial(pagina(con_texto=False), "180°")
    for n in (1, 3):
        guardar(str(tmp_path / f"Tomo {n:03}.png"), rotate_initial(pagina(), "180°"))
    for n in (2, 4):
        guardar(str(tmp_path / f"Tomo {n:03}.png"), muda)
    ajustes, motivo = resolver(tmp_path, "Tomo 002.png", muda)
    assert ajustes["rot"] == "180°" and "páginas de al lado" in motivo
    # La última solo tiene vecinas a un lado: podría ser una contraportada escaneada aparte.
    ajustes, motivo = resolver(tmp_path, "Tomo 004.png", muda)
    assert ajustes["rot"] == "Sin rotación" and "Conviene revisarla" in motivo


def test_no_toca_un_giro_elegido_a_mano(tmp_path):
    ajustes = {"rot": "90° horario"}
    assert orientacion.resolver_giro(ajustes, str(tmp_path), "x.png", pagina(), False) == ("", False)
    assert ajustes["rot"] == "90° horario"


def test_vista_previa_y_exportacion_coinciden(cliente, tmp_path):
    entrada, salida = tmp_path / "entrada", tmp_path / "salida"
    guardar(str(entrada / "Tomo 001.png"), rotate_initial(pagina(), "90° horario"))
    guardar(str(entrada / "Tomo 002.png"), pagina())
    datos = {"in_dir": str(entrada), "rel_path": "Tomo 001.png",
             "settings": {"rot": "Automática", "is_double": True, "deskew": False}}
    vista = cliente.post("/api/preview_image", json=datos).json()
    assert vista["resolved_rot"] == "90° antihorario" and (vista["width"], vista["height"]) == (900, 1280)
    estado = exportar(cliente, peticion(entrada, salida, rot_mode="Automática", make_cbz=False))
    assert "Giradas automáticamente: 1 (Tomo 001.png)" in estado["status"]
    for nombre in ("Tomo 001.jpg", "Tomo 002.jpg"):
        img = cv2.imdecode(np.fromfile(str(salida / nombre), np.uint8), cv2.IMREAD_COLOR)
        assert np.abs(img.astype(int) - pagina()).mean() < 3
