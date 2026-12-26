import math

import cv2
import numpy as np

from core.deskew import apply_rotation_angle, deskew_con_motivo, rotate_initial


# Busca el pliegue físico entre las dos páginas y comprueba si el dibujo lo cruza.
_ANCHO_ANALISIS = 1600        # ancho de trabajo; los tamaños en píxeles de abajo se refieren a él
_ASPECTO_DOBLE = 1.12         # ancho/alto mínimo del papel para poder contener dos páginas
_DESVIO_LOMO = 0.028          # distancia máxima del lomo al centro del papel (fracción de su ancho)
_LOMO_MINIMO = 0.30           # persistencia mínima del pliegue de arriba abajo
_TRAZOS_AMBOS_LADOS = 0.30    # fracción de la altura con dibujo pegado al lomo por los dos lados
_CONTINUIDAD_MINIMA = 2.2     # parecido entre los trazos de un lado y otro, frente al azar


def _caja_papel(gris: np.ndarray) -> tuple[int, int, int, int]:
    """Extremos (x1, y1, x2, y2) de la zona clara, sin el fondo oscuro del escáner."""
    h, w = gris.shape
    columnas = np.percentile(gris[int(0.1 * h):max(1, int(0.9 * h))], 75, axis=0) > 110
    k = max(3, w // 100)
    columnas = np.convolve(columnas.astype(float), np.ones(k) / k, "same") > 0.5
    filas = np.percentile(gris[:, int(0.1 * w):max(1, int(0.9 * w))], 60, axis=1) > 110

    def extremos(mascara):
        idx = np.flatnonzero(mascara)
        return (int(idx[0]), int(idx[-1]) + 1) if len(idx) else (0, len(mascara))
    (x1, x2), (y1, y2) = extremos(columnas), extremos(filas)
    return x1, y1, x2, y2


def _inclinar(zona: np.ndarray, angulo: float) -> np.ndarray:
    """Desplaza cada fila para que una recta inclinada `angulo` grados quede vertical."""
    h, w = zona.shape
    t = math.tan(math.radians(angulo))
    matriz = np.array([[1, t, -t * h / 2], [0, 1, 0]], dtype=np.float32)
    return cv2.warpAffine(zona, matriz, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def _buscar_lomo(zona: np.ndarray, centro: float, ancho_papel: int) -> dict | None:
    """Pliegue entre páginas: un escalón de brillo casi vertical que se mantiene en toda la altura.

    Un marco de viñeta o una canaleta interna solo cubren una parte. Por eso se puntúan las bandas en las
    que peor se ve, no la media. Devuelve {x, corte, angulo, persistencia} o None."""
    margen = _DESVIO_LOMO * ancho_papel
    a, b = max(0, int(centro - margen) - 2), min(zona.shape[1] - 3, int(centro + margen))
    if b - a < 3 or zona.shape[0] < 64:
        return None
    candidatos = []
    for angulo in np.arange(-2.0, 2.01, 0.25):
        rect = _inclinar(zona, angulo)
        paso = rect[:, a + 3:b + 3] - rect[:, a:b]
        signo = np.sign(paso) * (np.abs(paso) > 4)
        bandas = np.stack([trozo.mean(axis=0) for trozo in np.array_split(signo, 16)])
        # Una línea impresa (marco de viñeta) es oscura y estrecha; el pliegue solo cambia de tono.
        oscuro = (rect[:, a:b + 6] < 110).mean(axis=0)
        linea = np.array([oscuro[i:i + 5].max() for i in range(b - a)])
        for sentido in (1, -1):
            peores = np.sort(bandas * sentido, axis=0)[:6].mean(axis=0)
            valor = peores - 0.3 * linea
            k = int(np.argmax(valor))
            candidatos.append((float(valor[k]), float(peores[k]), a + k + 1.5, float(angulo)))
    _valor, persistencia, x, angulo = max(candidatos)
    # Si cae sobre un marco de viñeta, se corta por el papel limpio que haya al lado, hacia el centro.
    oscuro = (_inclinar(zona, angulo) < 110).mean(axis=0)
    tinta = np.array([oscuro[max(0, i - 4):i + 5].max() for i in range(len(oscuro))])
    corte, inicio = x, int(round(x))
    if tinta[inicio] > 0.5:
        paso_x = 1 if centro >= x else -1
        for i in range(inicio, inicio + paso_x * int(0.012 * ancho_papel), paso_x):
            if 0 <= i < len(tinta) and tinta[i] < 0.25:
                corte = float(i)
                break
    return {"x": x, "corte": corte, "angulo": angulo, "persistencia": persistencia}


def _continuidad(zona: np.ndarray, lomo: dict) -> tuple[bool, float, float]:
    """¿El dibujo cruza el lomo? Devuelve (cruza, trazos a ambos lados, parecido).

    Compara el perfil de grises a un lado y otro del pliegue, tramo a tramo, admitiendo un pequeño
    desplazamiento por las diagonales. El parecido se mide frente al que tienen tramos de otra altura."""
    rect = _inclinar(zona, lomo["angulo"])
    x = int(round(lomo["x"]))
    if x < 20 or x + 20 >= rect.shape[1]:
        return False, 0.0, 0.0
    # Se iguala el blanco del papel de cada columna para quitar la sombra del pliegue.
    rect = rect[:, x - 20:x + 21]
    rect = np.minimum(1.0, rect / np.maximum(120.0, np.percentile(rect, 92, axis=0)))
    alto, n = rect.shape[0], 40
    s = int(0.015 * alto)
    inicios = np.arange(s, alto - n - s, n // 2)
    if len(inicios) < 8:
        return False, 0.0, 0.0

    def normal(v):
        v = v - v.mean(axis=-1, keepdims=True)
        return v / np.sqrt((v * v).sum(axis=-1, keepdims=True) + n * 0.03 ** 2)

    medidas = []
    for salto in (4, 6, 9):                                # distancia al pliegue
        izq = rect[:, 20 - salto - 6:20 - salto].mean(axis=1)
        der = rect[:, 21 + salto:27 + salto].mean(axis=1)
        va = np.stack([izq[i:i + n] for i in inicios])
        vb = np.stack([[der[i + d:i + d + n] for d in range(-s, s + 1)] for i in inicios])
        contraste = np.stack([va.std(axis=1), vb[:, s].std(axis=1)])
        ambos = contraste.min(axis=0) > 0.06
        alguno = contraste.max(axis=0) > 0.06
        if alguno.sum() < 4:
            medidas.append((float(ambos.mean()), 0.0))
            continue
        parecido = np.einsum("in,jsn->ijs", normal(va), normal(vb))
        parecido -= np.abs(va.mean(axis=1)[:, None, None] - vb.mean(axis=2)[None])
        parecido = parecido.max(axis=2)
        propio = np.diag(parecido)
        lejos = np.abs(np.subtract.outer(np.arange(len(inicios)), np.arange(len(inicios)))) > 1
        rango = (((parecido < propio[:, None]) & lejos).sum(axis=1) / lejos.sum(axis=1)
                 + ((parecido < propio[None]) & lejos).sum(axis=0) / lejos.sum(axis=0)) / 2
        z = (rango[alguno].mean() - 0.5) * math.sqrt(6 * alguno.sum())
        claros = float((ambos & (propio > 0.7) & (rango > 0.9)).mean())
        medidas.append((float(ambos.mean()), float(z + 10 * claros)))
    trazos, valor = (float(v) for v in np.mean(medidas, axis=0))
    return trazos >= _TRAZOS_AMBOS_LADOS and valor >= _CONTINUIDAD_MINIMA, trazos, valor


def _canaleta_blanca(zona: np.ndarray, centro: float, x1: int, x2: int) -> tuple[float, bool] | None:
    """Sin pliegue visible (páginas digitales): franja sin tinta en el centro del papel.
    Devuelve (x del corte, acotada por contenido a ambos lados) o None."""
    tinta = (zona < 185).mean(axis=0)
    limpia = tinta < 0.02
    ancho = x2 - x1
    c = int(centro)
    cerca = [i for i in range(int(c - 0.02 * ancho), int(c + 0.02 * ancho) + 1)
             if 0 <= i < len(limpia) and limpia[i]]
    if not cerca:
        return None
    izq = der = min(cerca, key=lambda i: abs(i - c))
    while izq > x1 and limpia[izq - 1]:
        izq -= 1
    while der < x2 - 1 and limpia[der + 1]:
        der += 1
    margen = 0.03 * ancho
    acotada = izq > x1 + margen and der < x2 - margen
    if acotada:
        if der - izq > 0.15 * ancho:                       # solapas de sobrecubierta y similares
            return None
        # Si hay más franjas verticales como esta, es la rejilla de viñetas de una sola página.
        cambios = np.flatnonzero(np.diff(np.concatenate(([0], limpia[x1:x2].astype(np.int8), [0]))))
        otras = [(a, b) for a, b in zip(cambios[::2] + x1, cambios[1::2] + x1)
                 if a > x1 + margen and b < x2 - margen and (b <= izq or a > der)]
        if any(b - a >= 0.6 * (der - izq) for a, b in otras):
            return None
        return (izq + der) / 2, True
    if izq <= x1 + margen and der >= x2 - margen:
        return None
    return float(min(max(c, izq + 2), der - 2)), False


def detect_spread_adaptive(img: np.ndarray) -> dict:
    """Decide si un escaneo contiene dos páginas independientes y dónde cortarlo. No modifica la imagen.

    1. Delimita el papel y descarta los que no son apaisados.
    2. Busca el lomo cerca del centro del papel. Si lo hay, corta por él salvo que el dibujo lo cruce.
    3. Sin lomo visible, solo corta por una canaleta blanca central, y pide revisión.

    Claves: dividir, tipo, x_px, x_pct, split_ratio, confianza_clasificacion, confianza_localizacion
    (0-1, no es una probabilidad), confianza_localizacion_label, revision_manual, motivos,
    lomo_estimado_pct, angulo_lomo, trazos_en_lomo, continuidad."""
    base = {
        "dividir": False, "tipo": "individual", "x_px": None, "x_pct": None, "split_ratio": None,
        "confianza_clasificacion": "alta", "confianza_localizacion": None,
        "confianza_localizacion_label": None, "revision_manual": False, "motivos": [],
        "lomo_estimado_pct": None, "angulo_lomo": None, "trazos_en_lomo": None, "continuidad": None,
    }
    h, w = img.shape[:2]
    if h < 40 or w < 40:
        base["motivos"] = ["imagen vacía o demasiado pequeña"]
        return base
    escala = _ANCHO_ANALISIS / w
    gris = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY),
                      (_ANCHO_ANALISIS, max(20, int(round(h * escala)))),
                      interpolation=cv2.INTER_AREA if escala < 1 else cv2.INTER_LINEAR)
    x1, y1, x2, y2 = _caja_papel(gris)
    aspecto = (x2 - x1) / max(1, y2 - y1)
    if aspecto <= _ASPECTO_DOBLE:
        base["motivos"] = [f"el papel no es apaisado (ancho/alto {aspecto:.2f})"]
        return base

    margen = int(0.02 * (y2 - y1))
    zona = cv2.GaussianBlur(gris[y1 + margen:y2 - margen], (3, 3), 0).astype(np.float32)
    centro = (x1 + x2) / 2

    def cortar(x, tipo, confianza, revisar, motivo):
        px = max(1, min(w - 1, int(round(x / escala))))
        base.update(
            dividir=True, tipo=tipo, x_px=px, x_pct=round(100 * px / w, 2), split_ratio=round(px / w, 6),
            confianza_clasificacion="alta" if confianza >= 0.8 else "media",
            confianza_localizacion=round(confianza, 3),
            confianza_localizacion_label="alta" if confianza >= 0.8 else "media",
            revision_manual=revisar, motivos=[motivo])
        return base

    lomo = _buscar_lomo(zona, centro, x2 - x1)
    # En una imagen vertical el papel apaisado es excepcional: se exige un lomo muy claro.
    minimo = _LOMO_MINIMO if w > h * _ASPECTO_DOBLE else 0.8
    cruza, trazos, continuidad = _continuidad(zona, lomo) if lomo else (False, 0.0, 0.0)
    if lomo and lomo["persistencia"] >= minimo:
        base.update(lomo_estimado_pct=round(100 * lomo["x"] / _ANCHO_ANALISIS, 2), angulo_lomo=lomo["angulo"],
                    trazos_en_lomo=round(trazos, 2), continuidad=round(continuidad, 2))
        if cruza:
            base.update(tipo="ilustracion_doble", confianza_clasificacion="media", revision_manual=True,
                        motivos=["el dibujo cruza el lomo: ilustración a doble página"])
            return base
        dudoso = trazos >= _TRAZOS_AMBOS_LADOS or lomo["persistencia"] < 0.5
        return cortar(lomo["corte"], "doble_independiente", min(1.0, lomo["persistencia"]), dudoso,
                      "lomo visible y el dibujo no lo cruza")
    if minimo > _LOMO_MINIMO:
        base["motivos"] = ["imagen vertical sin un lomo claro"]
        return base
    hueco = _canaleta_blanca(zona, centro, x1, x2)
    if hueco is not None:
        x, acotada = hueco
        return cortar(x, "doble_independiente" if acotada else "unilateral_blanco", 0.6, True,
                      "sin lomo visible; franja blanca en el centro")
    base.update(tipo="continua", confianza_clasificacion="media",
                motivos=["sin lomo visible ni franja blanca central"])
    return base


_AUTOMATICO = ("auto", "automática", "automatica", "auto_spread")


def _resolve_auto_settings(settings: dict, img_rotated: np.ndarray) -> dict | None:
    """Resuelve is_double ("auto", texto o booleano) en `settings`. En automático, si se divide y el usuario no ha
    fijado el corte a mano, pone también el split_ratio detectado y devuelve los datos del detector."""
    raw = settings.get("is_double", True)
    texto = raw.strip().lower() if isinstance(raw, str) else None
    if texto not in _AUTOMATICO:
        settings["is_double"] = texto not in ("split", "dividir", "false", "0") if texto is not None else bool(raw)
        return None
    det = detect_spread_adaptive(img_rotated)
    settings["is_double"] = not det["dividir"]
    if det["dividir"] and not settings.get("split_ratio_manual"):
        settings["split_ratio"] = det["split_ratio"]
    return det


def ajustes_pagina_blanca(settings: dict) -> dict:
    """Una página en blanco no tiene nada que enderezar, y solo se divide si se ha pedido expresamente."""
    raw = settings.get("is_double", True)
    if isinstance(raw, str) and raw.strip().lower() in _AUTOMATICO:
        raw = True
    return {**settings, "is_double": raw, "deskew": False}


def _get_split_x(width: int, settings: dict) -> int:
    ratio = float(settings.get("split_ratio", 0.5))
    ratio = max(0.15, min(0.85, ratio))
    return max(1, min(width - 1, int(round(width * ratio))))


def angulo_manual(settings: dict, clave: str) -> float:
    """Ajuste manual de la página entera ("full") o de una mitad ("left"/"right")."""
    if clave == "full":
        return float(settings.get("manual_angle") or 0.0)
    return float((settings.get("half_angles") or {}).get(clave) or 0.0)


def recorte_manual(settings: dict, clave: str, w: int, h: int):
    """Recorte dibujado a mano, guardado en proporción (0..1), en píxeles de una imagen de w x h. None si no hay."""
    modos = settings.get("manual_crop_modes") or {}
    rel = modos.get("full") if clave == "full" else (modos.get("split") or {}).get(clave)
    if not isinstance(rel, (list, tuple)) or len(rel) != 4:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in rel)
    except (TypeError, ValueError):
        return None
    if not all(map(math.isfinite, (x1, y1, x2, y2))) or x2 <= x1 or y2 <= y1:
        return None
    x1 = max(0, min(int(round(x1 * w)), w - 1))
    y1 = max(0, min(int(round(y1 * h)), h - 1))
    x2 = max(x1 + 1, min(int(round(x2 * w)), w))
    y2 = max(y1 + 1, min(int(round(y2 * h)), h))
    return (x1, y1, x2, y2)


def zonas_pagina(rotada: np.ndarray, settings: dict) -> list:
    """[(clave, imagen)] de izquierda a derecha: la página entera ("full") o sus dos mitades ("left", "right")."""
    if settings["is_double"]:
        return [("full", rotada)]
    x = _get_split_x(rotada.shape[1], settings)
    return [("left", rotada[:, :x]), ("right", rotada[:, x:])]


def _partes_pagina(img: np.ndarray, settings: dict, oriental: bool, angulos: dict,
                   deep_analysis: bool = True) -> list:
    """Partes de un escaneo giradas y enderezadas, en orden de lectura: [(clave, imagen, recorte manual o None)].

    `settings["is_double"]` ya resuelto (no "auto"). `angulos` guarda los ángulos detectados de esta página para
    que la segunda pasada de la exportación use los mismos."""
    zonas = zonas_pagina(rotate_initial(img, settings["rot"]), settings)
    if oriental:
        zonas.reverse()
    partes = []
    for clave, zona in zonas:
        # El ajuste manual se suma al automático: el usuario lo mide sobre la imagen ya enderezada.
        angulo = angulo_manual(settings, clave)
        if settings.get("deskew"):
            if clave not in angulos:
                angulos[clave] = deskew_con_motivo(zona, settings.get("deskew_method") or "legacy", deep_analysis)[0]
            angulo += angulos[clave]
        parte = apply_rotation_angle(zona, angulo)
        partes.append((clave, parte, recorte_manual(settings, clave, parte.shape[1], parte.shape[0])))
    return partes
