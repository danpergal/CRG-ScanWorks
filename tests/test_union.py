import base64

import cv2
import numpy as np
import pytest

from core.deskew import apply_rotation_angle
from core.union import capas, medir_union, recorte_unida, unir
from services.union import leer_union, uniones_validas
from tests.test_correcciones import exportar, peticion


def _dibujo(ancho=1500, alto=1000, semilla=3):
    """Un dibujo a doble página con detalle por todas partes."""
    azar = np.random.default_rng(semilla)
    img = np.full((alto, ancho, 3), 235, np.uint8)
    for _ in range(420):
        x, y, r = int(azar.integers(0, ancho)), int(azar.integers(0, alto)), int(azar.integers(8, 45))
        color = tuple(int(c) for c in azar.integers(0, 230, 3))
        if azar.random() < 0.5:
            cv2.circle(img, (x, y), r, color, -1)
        else:
            cv2.rectangle(img, (x, y), (x + r, y + 2 * r), color, -1)
    return img


def _escaneos(dibujo, solape=70, giro=0.7, baja=14):
    """Las dos páginas por separado; la segunda, algo torcida y más baja."""
    alto, ancho = dibujo.shape[:2]
    izq, der = dibujo[:, :ancho // 2 + solape], dibujo[:, ancho // 2 - solape:]
    m = cv2.getRotationMatrix2D((der.shape[1] / 2, alto / 2), giro, 1.0)
    m[1, 2] += baja
    return izq.copy(), cv2.warpAffine(der, m, (der.shape[1], alto), borderValue=(15, 15, 15))


def _diferencia(unida, dibujo):
    """Diferencia media con el dibujo original, sin los bordes, donde el giro deja huecos."""
    arriba = unida.shape[0] - dibujo.shape[0]
    mejor = 255.0
    for y in range(arriba + 1):
        trozo = unida[y:y + dibujo.shape[0], :dibujo.shape[1]]
        if trozo.shape[1] < dibujo.shape[1] - 30:
            return 255.0
        ancho = trozo.shape[1] - 30
        mejor = min(mejor, float(cv2.absdiff(trozo[60:-60, 30:ancho], dibujo[60:-60, 30:ancho]).mean()))
    return mejor


def test_encaja_por_la_franja_comun():
    dibujo = _dibujo()
    izq, der = _escaneos(dibujo)
    medida = medir_union(izq, der)
    assert medida["solape"]
    unida = unir(izq, der, medida)
    assert _diferencia(unida, dibujo) < 4
    movida = unir(izq, der, medida, dx=12, dy=-9)
    assert movida.shape[1] == unida.shape[1] + 12 and _diferencia(movida, dibujo) > 8


def test_el_pliegue_queda_en_el_escaneo_en_que_menos_se_nota():
    dibujo = _dibujo()
    izq, der = _escaneos(dibujo, giro=0, baja=0)
    der[:, 68:73] = (0, 255, 0)                          # hueco del pliegue, solo visible en el segundo
    unida = unir(izq, der, medir_union(izq, der))
    assert _diferencia(unida, dibujo) < 3


def test_sin_dibujo_comun_se_juntan_por_el_borde():
    a, b = _dibujo(600, 900, 1), _dibujo(640, 930, 2)
    medida = medir_union(a, b)
    assert not medida["solape"]
    unida = unir(a, b, medida)
    assert unida.shape[0] == 930 and unida.shape[1] == pytest.approx(620 + 640, abs=60)
    assert unir(a, b, medida, dx=20).shape[1] == unida.shape[1] + 20
    assert unir(a, b, medida, dy=15).shape[0] == unida.shape[0] - 15
    for dx, dy in ((-2000, 0), (2000, 2000), (0, -2000)):                # ajustes disparatados: no falla
        assert unir(a, b, medida, dx=dx, dy=dy).size


@pytest.fixture()
def carpeta(tmp_path):
    entrada = tmp_path / "in"
    entrada.mkdir()
    dibujo = _dibujo()
    izq, der = _escaneos(dibujo)
    for nombre, img in (("001", _dibujo(760, 1000, 9)), ("002", izq), ("003", der), ("004", _dibujo(760, 1000, 8))):
        cv2.imwrite(str(entrada / f"{nombre}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 97])
    return entrada, dibujo


def _union(archivo, **cambios):
    return dict(file=archivo, rots=["Sin rotación"] * 2, derecha_primero=False, dx=0, dy=0, **cambios)


def _pagina(archivo, **cambios):
    return dict(file=archivo, rot="Sin rotación", deskew=False, crop=False, is_double=True, **cambios)


def test_exportar_una_pagina_unida(cliente, carpeta, tmp_path):
    entrada, dibujo = carpeta
    salida = tmp_path / "out"
    exportar(cliente, peticion(entrada, salida, make_cbz=False))
    assert len(list(salida.glob("*.jpg"))) == 4
    ajustes = {"1": _pagina("002.jpg", union=_union("003.jpg")), "2": _pagina("003.jpg")}
    estado = exportar(cliente, peticion(entrada, salida, make_cbz=False, overwrite=True, page_settings=ajustes))
    assert "Páginas unidas: 1 (002.jpg)" in estado["status"] and "3 páginas" in estado["status"]
    assert sorted(f.name for f in salida.glob("*.jpg")) == ["001.jpg", "002.jpg", "004.jpg"]     # la 003 antigua, fuera
    assert _diferencia(cv2.imread(str(salida / "002.jpg")), dibujo) < 5


def test_si_falta_un_escaneo_se_avisa_de_los_dos(cliente, carpeta, tmp_path):
    entrada, _dibujo_original = carpeta
    (entrada / "003.jpg").write_bytes(b"no es una imagen")
    estado = exportar(cliente, peticion(entrada, tmp_path / "out", make_cbz=False,
                                        page_settings={"1": _pagina("002.jpg", union=_union("003.jpg"))}))
    assert "2 archivo(s) no se pudieron leer" in estado["status"]


def test_vista_previa_de_una_union(cliente, carpeta):
    entrada, _ = carpeta

    def pedir(union, ruta="preview_image", **extra):
        return cliente.post(f"/api/{ruta}", json=dict(in_dir=str(entrada), rel_path="002.jpg",
                                                      settings=_pagina("002.jpg", union=union), **extra))
    r = pedir(_union("003.jpg")).json()
    assert r["join"] == {"overlap": True, "right_first": False} and r["width"] == pytest.approx(1500, abs=15)
    # El orden de lectura estaba al revés, pero el dibujo solo encaja por un lado.
    r = pedir({**_union("003.jpg"), "derecha_primero": True}).json()
    assert r["join"] == {"overlap": True, "right_first": False}
    r = pedir({**_union("003.jpg"), "derecha_primero": True, "fijo": True}).json()
    assert r["join"] == {"overlap": False, "right_first": True}
    r = pedir(_union("004.jpg"), "review_image").json()
    assert len(r["pages"]) == 1 and any(d.startswith("Unión:") for d in r["doubts"])
    assert pedir(_union("../fuera.jpg")).status_code == 400
    assert pedir(_union("no_existe.jpg")).status_code == 404
    assert pedir(_union("003.jpg"), original_only=True).json()["width"] > 1400
    assert pedir(None).json()["join"] is None


def test_uniones_validas():
    files = ["a", "b", "c", "d"]
    assert uniones_validas(files, {"a": {"union": _union("b")}, "b": {"union": _union("c")}}) == {"a": "b"}
    assert uniones_validas(files, {"b": {"union": _union("a")}, "c": {"union": _union("x")}}) == {}
    assert leer_union({"union": {"file": "b", "dx": "7", "dy": float("nan")}})["dx"] == 0
    assert leer_union({"union": "b"}) is None and leer_union({}) is None


def test_recorte_de_una_union(cliente, tmp_path):
    """El fondo del escáner se quita aunque la unión se enderece, y no se corta dibujo."""
    dibujo = _dibujo()
    alto, ancho = dibujo.shape[:2]
    escaner = np.full((alto + 120, ancho + 160, 3), 14, np.uint8)
    escaner[60:60 + alto, 80:80 + ancho] = dibujo
    centro = 80 + ancho // 2
    izq, der = escaner[:, :centro + 70], escaner[:, centro - 70:]
    m = cv2.getRotationMatrix2D((der.shape[1] / 2, der.shape[0] / 2), 0.8, 1.0)
    der = cv2.warpAffine(der, m, (der.shape[1], der.shape[0]), borderValue=(14, 14, 14))
    medida = medir_union(izq, der)
    assert medida["solape"]
    for angulo, dx, dy in ((0.0, 0, 0), (-0.6, 0, 0), (0.0, 0, -20)):
        unida = apply_rotation_angle(unir(izq, der, medida, dx, dy), angulo)
        x1, y1, x2, y2 = recorte_unida(unida, medida, dx, dy, angulo, 20)
        assert x2 - x1 == pytest.approx(ancho, abs=40) and alto - 50 <= y2 - y1 <= alto + 8
        borde = unida[y1:y2, x1:x2]
        for lado in (borde[:3], borde[-3:], borde[:, :3], borde[:, -3:]):
            assert np.median(lado) > 60                  # papel, no cristal negro


@pytest.mark.parametrize("comun", [True, False])
@pytest.mark.parametrize("dx, dy", [(0, 0), (17, -11), (-8, 9)])
def test_las_capas_componen_la_misma_union(comun, dx, dy):
    izq, der = _escaneos(_dibujo()) if comun else (_dibujo(600, 900, 1), _dibujo(640, 930, 2))
    medida = medir_union(izq, der)
    assert medida["solape"] == comun
    izquierda, opacidad, derecha = capas(izq, der, medida, dx, dy)
    m = opacidad[:, :, None] / 255
    compuesta = np.rint(izquierda * m + derecha * (1 - m))
    unida = unir(izq, der, medida, dx, dy)
    assert compuesta.shape == unida.shape and np.abs(compuesta - unida).max() <= 2


def test_capas_para_mover_con_el_raton(cliente, carpeta):
    entrada, _ = carpeta

    def pedir(union, **extra):
        return cliente.post("/api/join_layers", json=dict(in_dir=str(entrada), rel_path="002.jpg", angle=-0.7,
                                                          settings=_pagina("002.jpg", union=union), **extra))
    r = pedir(_union("003.jpg")).json()
    vista = cliente.post("/api/preview_image", json=dict(
        in_dir=str(entrada), rel_path="002.jpg", settings=_pagina("002.jpg", union=_union("003.jpg"), manual_angle=-0.7))).json()
    assert (r["width"], r["height"]) == (vista["width"], vista["height"])
    izquierda, derecha, entera = (cv2.imdecode(np.frombuffer(base64.b64decode(b), np.uint8), cv2.IMREAD_UNCHANGED)
                                  for b in (r["left_b64"], r["right_b64"], vista["image_b64"]))
    assert izquierda.shape[2] == 4 and izquierda.shape[:2] == derecha.shape[:2]
    m = izquierda[:, :, 3:] / 255
    compuesta = izquierda[:, :, :3] * m + derecha * (1 - m)
    assert np.abs(compuesta - entera)[40:-40, 40:-40].mean() < 5
    assert pedir(None).status_code == 400
    assert pedir(_union("no_existe.jpg")).status_code == 404 and pedir(_union("../x.jpg")).status_code == 400


def _rotulo(salto, raya=9):
    """Dos hojas negras con un rótulo que cruza el pliegue: la derecha está `salto` píxeles más alta y entre las dos se
    ve una raya de luz. Cada escaneo capta su página y una franja de la otra."""
    alto, ancho = 1400, 2000
    dibujo = np.full((alto, ancho, 3), 14, np.uint8)
    cv2.putText(dibujo, "ABSOLUTA", (150, 420), cv2.FONT_HERSHEY_DUPLEX, 11.0, (235, 235, 235), 40, cv2.LINE_AA)
    cv2.putText(dibujo, "CUARTA PARTE DE CINCO", (220, 640), cv2.FONT_HERSHEY_DUPLEX, 4.0, (225, 225, 225), 12, cv2.LINE_AA)
    for y in (500, 700):
        cv2.line(dibujo, (200, y), (1800, y), (230, 230, 230), 6)
    papel = np.concatenate([dibujo[:, :ancho // 2], np.full((alto, raya, 3), 120, np.uint8),
                            np.roll(dibujo[:, ancho // 2:], -salto, axis=0)], axis=1)
    papel = np.clip(papel + np.random.default_rng(1).normal(0, 2, papel.shape), 0, 255).astype(np.uint8)
    izq, der = papel[:, :ancho // 2 + 260].copy(), papel[:, ancho // 2 - 260:]
    m = np.float32([[1, 0, 0], [0, 1, 11]])
    return izq, cv2.warpAffine(der, m, (der.shape[1], alto), borderValue=(14, 14, 14))


def test_pagina_negra_con_escalon_en_el_pliegue():
    izq, der = _rotulo(salto=14)
    medida = medir_union(izq, der)
    assert medida["solape"] and medida["cierre"]
    dx, dy = medida["cierre"]["mover"]
    assert abs(dy - 14) <= 1 and -18 <= dx <= -8
    unida = unir(izq, der, medida)
    # Las rayas horizontales continúan y no queda luz en el pliegue.
    for y in (500, 700):
        filas = [int(np.argmax(cv2.blur(unida[y - 25:y + 40, x - 3:x + 4], (1, 5)).mean(axis=(1, 2)))) for x in (600, 940, 1060)]
        assert np.ptp(filas) <= 2, filas
    assert unida[900:1300, 960:1040].mean(axis=(0, 2)).max() < 25


def test_sin_escalon_no_se_mueve_nada():
    dibujo = _dibujo()
    assert medir_union(*_escaneos(dibujo))["cierre"] is None


def test_capas_con_escalon_componen_la_misma_union():
    izq, der = _rotulo(salto=14)
    medida = medir_union(izq, der)
    izquierda, opacidad, derecha = capas(izq, der, medida, 0, 0)
    a = opacidad.astype(np.float32).reshape(*izquierda.shape[:2], 1) / 255
    compuesta = izquierda * a + derecha * (1 - a)
    unida = unir(izq, der, medida)
    assert compuesta.shape == unida.shape
    assert np.abs(compuesta - unida).mean() < 1.5


def test_sin_dibujo_comun_no_se_agranda_un_recorte_corto():
    from core.union import _alturas_parecidas
    assert _alturas_parecidas([(0, 200, 900, 3000), (0, 100, 900, 3900)], 4200, 4200) == [(0, 200, 900, 4000), (0, 100, 900, 3900)]
    assert _alturas_parecidas([(0, 200, 900, 3950), (0, 100, 900, 3900)], 4200, 4200) == [(0, 200, 900, 3950), (0, 100, 900, 3900)]
