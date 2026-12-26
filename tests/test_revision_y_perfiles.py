"""Vista de revisión y perfiles. Ejecutar desde la carpeta de la aplicación:  python -m pytest tests"""
import base64
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import perfiles, preview  # noqa: E402
from tests.test_orientacion import guardar, pagina  # noqa: E402

AJUSTES = dict(rot_mode="Automática", reading_dir="oriental", default_mode="auto", uniform_mode="Igualar",
               contrast="Medio", deskew_method="legacy", do_crop=True, deep_analysis=True, make_cbz=True,
               keep_jpgs=False, pad_px=12, jpeg_quality=90, match_source_size=False)


def revisar(cliente, carpeta, nombre, **ajustes):
    r = cliente.post("/api/review_image", json={
        "in_dir": str(carpeta), "rel_path": nombre,
        "settings": {"rot": "Sin rotación", "deskew": False, "crop": False, "is_double": True, **ajustes}})
    assert r.status_code == 200, r.text
    return r.json()


def test_miniaturas_con_recorte_y_division(cliente, tmp_path):
    guardar(str(tmp_path / "Tomo 001.png"), pagina())
    entera = revisar(cliente, tmp_path, "Tomo 001.png",
                     manual_crop_modes={"full": [0.1, 0.1, 0.9, 0.6], "split": {}})
    (p,) = entera["pages"]
    assert (p["width"], p["height"], p["auto_crop"]) == (720, 640, False)
    mini = cv2.imdecode(np.frombuffer(base64.b64decode(p["image_b64"]), np.uint8), cv2.IMREAD_COLOR)
    assert max(mini.shape[:2]) == preview.LADO_MINIATURA and entera["doubts"] == []
    partida = revisar(cliente, tmp_path, "Tomo 001.png", is_double=False, split_ratio=0.4)
    assert [(q["key"], q["width"]) for q in partida["pages"]] == [("left", 360), ("right", 540)]


def test_avisa_si_no_sabe_la_posicion(cliente, tmp_path):
    guardar(str(tmp_path / "Tomo 001.png"), pagina(con_texto=False))
    assert revisar(cliente, tmp_path, "Tomo 001.png", rot="Automática")["doubts"][0].startswith("Giro")
    assert revisar(cliente, tmp_path, "Tomo 001.png", rot="180°")["doubts"] == []


def test_la_duda_del_corte_sigue_hasta_que_se_cambia(cliente, tmp_path):
    guardar(str(tmp_path / "Tomo 001.png"), pagina())
    detector = {"dividir": False, "revision_manual": True, "motivos": ["el dibujo cruza el lomo"]}
    duda = revisar(cliente, tmp_path, "Tomo 001.png", detector_info=detector)["doubts"]
    assert duda == ["División: se deja entera. Motivo: el dibujo cruza el lomo."]
    assert revisar(cliente, tmp_path, "Tomo 001.png", detector_info=detector, is_double=False)["doubts"] == []


def test_perfiles(cliente):
    assert cliente.get("/api/profiles").json() == {"perfiles": {}, "ultimos": None}
    r = cliente.post("/api/profiles/save", json={"name": "  Manga   B/N ñ ", "settings": AJUSTES})
    assert r.json()["perfiles"] == {"Manga B/N ñ": AJUSTES}
    cliente.post("/api/profiles/last", json={"settings": {**AJUSTES, "pad_px": 5, "profile": "Manga B/N ñ"}})
    datos = cliente.get("/api/profiles").json()
    assert datos["ultimos"]["pad_px"] == 5 and datos["perfiles"]["Manga B/N ñ"]["pad_px"] == 12
    assert cliente.post("/api/profiles/save", json={"name": " ", "settings": AJUSTES}).status_code == 400
    assert cliente.post("/api/profiles/save", json={"name": "x", "settings": {"pad_px": 1}}).status_code == 422
    datos = cliente.post("/api/profiles/delete", json={"name": "Manga B/N ñ"}).json()
    assert datos["perfiles"] == {} and datos["ultimos"]["pad_px"] == 5


def test_un_archivo_de_perfiles_danado_se_aparta(cliente):
    ruta = perfiles.ruta_perfiles()
    os.makedirs(os.path.dirname(ruta))
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("{roto")
    assert cliente.get("/api/profiles").json() == {"perfiles": {}, "ultimos": None}
    assert os.path.exists(ruta + ".dañado")
