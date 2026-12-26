"""Pruebas de la exportación completa, los archivos y la seguridad del servidor local."""
import io
import json
import os
import re
import sys
import zipfile

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageCms

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import Manga_Splitter_Web as web  # noqa: E402
from core import io_files  # noqa: E402
from core.version import APP_VERSION  # noqa: E402
from tests.test_correcciones import exportar, pagina, peticion  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tamano(ruta):
    with Image.open(ruta) as img:
        return img.size


# --- Tamaño común -----------------------------------------------------------
def test_verticales_iguales_y_horizontales_iguales(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    medidas = [(300, 420), (310, 415), (260, 430), (300, 500), (640, 420), (600, 430), (700, 410)]
    for i, (w, h) in enumerate(medidas):
        pagina(str(entrada / f"{i + 1:03}.jpg"), w, h)
    Image.new("RGB", (500, 700), (250, 250, 250)).save(entrada / "008.jpg")         # página en blanco
    exportar(cliente, peticion(entrada, salida, uniform_mode="Igualar", make_cbz=False))
    vistos = {}
    for f in salida.glob("*.jpg"):
        w, h = tamano(f)
        vistos.setdefault(w > h, set()).add((w, h))
    assert len(list(salida.glob("*.jpg"))) == 8
    assert len(vistos[False]) == 1 and len(vistos[True]) == 1


def test_desactivado_no_cambia_el_tamano(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    pagina(str(entrada / "001.jpg"), 300, 420)
    pagina(str(entrada / "002.jpg"), 330, 500)
    exportar(cliente, peticion(entrada, salida, make_cbz=False))
    assert tamano(salida / "001.jpg") == (300, 420) and tamano(salida / "002.jpg") == (330, 500)


# --- Archivos ---------------------------------------------------------------
def test_conserva_perfil_de_color_y_resolucion(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    pagina(str(entrada / "001.jpg"))
    perfil = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.open(entrada / "001.jpg").save(entrada / "001.jpg", icc_profile=perfil, dpi=(300, 300), quality=95)
    exportar(cliente, peticion(entrada, salida, make_cbz=False))
    with Image.open(salida / "001.jpg") as img:
        assert img.info["icc_profile"] == perfil
        assert round(img.info["dpi"][0]) == 300


def test_calidad_minima_al_aproximar_el_peso(tmp_path):
    ruido = np.random.default_rng(1).integers(0, 255, (300, 300, 3), np.uint8)
    _peso, calidad = io_files.save_jpeg_target_size(ruido, str(tmp_path / "a.jpg"), 1000, 93)
    assert calidad == io_files.CALIDAD_MINIMA_PESO


def test_procesadas_no_se_lee_en_ningun_nivel(tmp_path):
    for ruta in ("001.jpg", "Procesadas/001.jpg", "Tomo 1/002.jpg", "Tomo 1/procesadas/002.jpg"):
        pagina(str(tmp_path / ruta))
    assert [f.replace(os.sep, "/") for f in io_files.list_image_files(str(tmp_path))] == ["001.jpg", "Tomo 1/002.jpg"]


def test_nombres_con_superindices(tmp_path):
    for nombre in ("1²3.jpg", "2.jpg", "10.jpg"):
        pagina(str(tmp_path / nombre))
    assert io_files.list_image_files(str(tmp_path)) == ["1²3.jpg", "2.jpg", "10.jpg"]


def test_un_cbz_a_medias_no_sustituye_al_anterior(monkeypatch, tmp_path):
    pagina(str(tmp_path / "001.jpg"))
    io_files.build_cbz(str(tmp_path), ["001.jpg"], "comic")
    antes = (tmp_path / "comic.cbz").read_bytes()

    def fallar(*_a, **_k):
        raise OSError("disco lleno")
    monkeypatch.setattr(zipfile.ZipFile, "write", fallar)
    with pytest.raises(OSError):
        io_files.build_cbz(str(tmp_path), ["001.jpg"], "comic")
    assert (tmp_path / "comic.cbz").read_bytes() == antes
    assert sorted(os.listdir(tmp_path)) == ["001.jpg", "comic.cbz"]


def test_avisa_de_los_tiff_de_varias_paginas(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    entrada.mkdir()
    hojas = [Image.effect_noise((200, 300), 80).convert("RGB") for _ in range(3)]
    hojas[0].save(entrada / "001.tif", save_all=True, append_images=hojas[1:])
    info = cliente.post("/api/list_details", json={"in_dir": str(entrada)}).json()["items"][0]["info"]
    assert "TIFF de 3 páginas" in info
    estado = exportar(cliente, peticion(entrada, salida, make_cbz=False))
    assert "001.tif" in estado["status"] and "solo se ha usado la primera" in estado["status"]


@pytest.mark.parametrize("extension", ["jpg", "png", "tif", "webp"])
def test_se_respeta_la_orientacion_exif(cliente, tmp_path, extension):
    exif = Image.Exif()
    exif[274] = 6
    ruta = tmp_path / f"a.{extension}"
    Image.new("RGB", (60, 40), (200, 100, 50)).save(ruta, exif=exif)
    lista = cliente.post("/api/list_details", json={"in_dir": str(tmp_path)}).json()["items"]
    assert lista[0]["info"].startswith("40x60")
    assert io_files._imread_unicode(str(ruta)).shape == (60, 40, 3)


def test_paginas_ya_divididas_son_un_solo_comic():
    archivos = ["Tomo 001.jpg", "Tomo 002_1.jpg", "Tomo 002_2.jpg", "Tomo 003_1.jpg", "Tomo 003_2.jpg"]
    assert [n for n, _l in io_files.agrupar_por_comic(archivos)] == ["Tomo"]


def test_no_deja_archivos_temporales(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    pagina(str(entrada / "001.jpg"))
    salida.mkdir()
    (salida / f"001.jpg.{'a' * 32}.tmp.jpg").write_bytes(b"x")
    (salida / f"viejo.cbz.{'b' * 32}.tmp").write_bytes(b"x")
    exportar(cliente, peticion(entrada, salida, overwrite=True))
    assert sorted(os.listdir(salida)) == ["001.jpg", "mi comic.cbz"]


def test_archivo_ilegible_se_omite_y_se_avisa(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    pagina(str(entrada / "001.jpg"))
    (entrada / "002.jpg").write_bytes(b"esto no es una imagen")
    estado = exportar(cliente, peticion(entrada, salida))
    assert "002.jpg" in estado["status"]
    assert (salida / "001.jpg").is_file() and not (salida / "002.jpg").exists()


# --- Páginas en blanco ------------------------------------------------------
def test_pagina_en_blanco_se_copia_sin_recomprimir(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    entrada.mkdir()
    Image.new("RGB", (400, 600), (250, 250, 248)).save(entrada / "001.jpg", quality=90)
    exportar(cliente, peticion(entrada, salida, do_crop=True, do_deskew=True, default_is_double="auto", make_cbz=False))
    assert (salida / "001.jpg").read_bytes() == (entrada / "001.jpg").read_bytes()


def test_pagina_en_blanco_se_divide_y_gira_si_se_pide(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    entrada.mkdir()
    Image.new("RGB", (400, 600), (250, 250, 248)).save(entrada / "001.jpg")
    ajustes = dict(file="001.jpg", rot="90° horario", is_double=False, split_ratio=0.5, crop=False, deskew=False)
    vista = cliente.post("/api/preview_image", json=dict(in_dir=str(entrada), rel_path="001.jpg", settings=ajustes)).json()
    assert vista["is_blank_page"] and set(vista["zones"]) == {"left", "right"}
    exportar(cliente, peticion(entrada, salida, make_cbz=False, page_settings={"0": ajustes}))
    assert [tamano(salida / f"001_{i}.jpg") for i in (1, 2)] == [(300, 400)] * 2


def test_pagina_en_blanco_sobre_el_cristal_pierde_el_negro(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    entrada.mkdir()
    img = np.full((1400, 1000, 3), 12, np.uint8)
    img[40:1340, :900] = 240
    cv2.imwrite(str(entrada / "001.png"), img)
    exportar(cliente, peticion(entrada, salida, do_crop=True, make_cbz=False))
    assert cv2.imread(str(salida / "001.jpg")).min() > 200


# --- Servidor ---------------------------------------------------------------
def test_la_api_exige_la_cabecera():
    sin = TestClient(web.app, base_url="http://127.0.0.1")
    assert sin.get("/api/status").status_code == 403
    assert sin.get("/api/resume_info", params={"out_dir": "/"}).status_code == 403
    assert sin.post("/api/shutdown").status_code == 403
    assert TestClient(web.app, base_url="http://malo.example", headers={"X-Splitter": "1"}).get("/api/status").status_code == 403


def test_no_se_puede_incrustar_ni_ver_la_documentacion():
    sin = TestClient(web.app, base_url="http://127.0.0.1")
    r = sin.get("/")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"] and r.headers["x-frame-options"] == "DENY"
    assert all(sin.get(ruta).status_code == 404 for ruta in ("/docs", "/redoc", "/openapi.json"))


def test_version_unica_y_archivos_de_la_interfaz():
    sin = TestClient(web.app, base_url="http://127.0.0.1")
    html = sin.get("/").text
    assert "__VERSION__" not in html and f"v{APP_VERSION}" in html
    for ruta in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
        assert ruta.endswith(APP_VERSION) and sin.get(ruta).status_code == 200
    with io.open(os.path.join(RAIZ, "VERSION.txt"), encoding="utf-8") as f:
        assert APP_VERSION in f.read()


def test_reanudar_no_repite_lo_confirmado(cliente, tmp_path):
    entrada, salida = tmp_path / "in", tmp_path / "out"
    for n in ("001.jpg", "002.jpg", "003.jpg"):
        pagina(str(entrada / n))
    req = web.ProcessRequest(**peticion(entrada, salida, uniform_mode="Igualar"))
    vistos = []

    class Pausa:
        def is_set(self):
            return (salida / "001.jpg").exists()
    from services.export import run_export_worker
    run_export_worker(req, None, cancel_event=Pausa(), set_job=lambda **k: vistos.append(k),
                      validate_selected_files=web._validate_selected_files)
    assert vistos[-1]["paused"]
    assert not [f for f in os.listdir(salida) if ".tmp" in f]
    cp = json.loads((salida / ".manga_splitter_checkpoint.json").read_text("utf-8"))
    hechas = cp["processed_by_dest"]["."]
    marcas = {n: (salida / n).stat().st_mtime_ns for n in hechas}
    run_export_worker(req, cp, cancel_event=web.threading.Event(), set_job=lambda **k: vistos.append(k),
                      validate_selected_files=web._validate_selected_files)
    assert "3 páginas" in vistos[-1]["status"]
    assert hechas and all((salida / n).stat().st_mtime_ns == t for n, t in marcas.items())
    assert (salida / "mi comic.cbz").is_file()
