import numpy as np
import pytest
from PIL import Image

from core.crop import ajustar_a_altura, alinear_mitades
from services import medidas, perfiles
from services.checkpoint import atomic_json
from tests.test_correcciones import exportar, pagina, peticion
from tests.test_revision_y_perfiles import AJUSTES


def test_alinear_mitades_recorta_la_mas_alta_por_su_centro():
    a, b = (10, 100, 500, 1100), (0, 90, 480, 1111)
    assert alinear_mitades([a, b], [True, True]) == [a, (0, 101, 480, 1101)]
    assert alinear_mitades([a, b], [True, False]) == [a, b]               # la ajustada a mano no se toca
    assert alinear_mitades([a, (0, 0, 480, 1100)], [True, True]) == [a, (0, 0, 480, 1100)]      # difieren demasiado
    assert alinear_mitades([b], [True]) == [b]


@pytest.mark.parametrize("ancho, alto, final", [
    (600, 900, (660, 990)),
    (590, 900, (660, 990)),                                              # casi la misma proporción: mismo ancho
    (500, 900, (550, 990)),                                              # más estrecha: conserva la suya
    (600, 600, (600, 600)),                                              # muy baja: no se amplía
])
def test_ajustar_a_altura(ancho, alto, final):
    img = np.full((alto, ancho, 3), 40, np.uint8)
    nueva = ajustar_a_altura(img, 660, 990)
    assert (nueva.shape[1], nueva.shape[0]) == final and nueva.max() == 40       # sin blanco


def test_exportar_con_la_misma_altura(cliente, tmp_path, monkeypatch):
    """Las mitades salen con lo mismo que enseña la revisión, y todas las páginas a la misma altura."""
    cajas = {"left": (20, 10, 280, 410), "right": (20, 12, 285, 404)}
    monkeypatch.setattr(medidas, "recorte_escaneo",
                        lambda parte, *a: (0, 5, 230, 405) if parte.shape[1] == 250 else
                        cajas["left"] if parte[0, 0, 0] < 128 else cajas["right"])
    entrada, salida = tmp_path / "in", tmp_path / "out"
    pagina(str(entrada / "001.jpg"), 600, 420)
    doble = np.array(Image.open(entrada / "001.jpg"))
    doble[:8, :300], doble[:8, 300:] = 0, 255
    Image.fromarray(doble).save(entrada / "001.jpg", quality=95)
    pagina(str(entrada / "002.jpg"), 250, 420)
    comun = dict(do_crop=True, make_cbz=False)
    exportar(cliente, peticion(entrada, salida, uniform_mode="Alturas", **comun, page_settings={
        "0": dict(file="001.jpg", rot="Sin rotación", crop=True, is_double=False, split_ratio=0.5, deskew=False),
        "1": dict(file="002.jpg", rot="Sin rotación", crop=True, is_double=True, deskew=False)}))
    medidas_finales = {f.name: Image.open(f).size for f in salida.glob("*.jpg")}
    assert len(medidas_finales) == 3 and len({h for _w, h in medidas_finales.values()}) == 1
    assert len({w for w, _h in medidas_finales.values()}) > 1

    r = cliente.post("/api/review_image", json=dict(
        in_dir=str(entrada), rel_path="001.jpg", uniform_mode="Alturas",
        settings=dict(rot="Sin rotación", crop=True, is_double=False, split_ratio=0.5, deskew=False))).json()
    assert [p["height"] for p in r["pages"]] == [392, 392]


def test_los_ultimos_ajustes_antiguos_pasan_a_la_opcion_nueva(cliente):
    atomic_json(perfiles.ruta_perfiles(), {"perfiles": {"Mío": AJUSTES}, "ultimos": dict(AJUSTES)})
    datos = cliente.get("/api/profiles").json()
    assert "uniform_mode" not in datos["ultimos"] and datos["perfiles"]["Mío"]["uniform_mode"] == "Igualar"
    cliente.post("/api/profiles/last", json={"settings": AJUSTES})       # elegido ya en esta versión: se respeta
    assert cliente.get("/api/profiles").json()["ultimos"]["uniform_mode"] == "Igualar"
