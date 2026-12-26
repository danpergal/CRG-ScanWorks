"""Une dos escaneos sueltos en una página doble.

Si los dos escaneos comparten una franja junto al pliegue, se encajan por ella. Si no, se enderezan y
recortan por separado y se juntan borde con borde."""
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import cv2
import numpy as np

from core.crop import recorte_escaneo
from core.deskew import apply_rotation_angle, deskew_con_motivo

_FRANJA = 0.4                 # parte de cada escaneo, junto a la unión, en la que se busca dibujo repetido
_ALTO_BUSQUEDA = 2100         # alto de trabajo para buscar puntos comunes
_PUNTOS_MINIMOS = 25          # puntos comunes para fiarse del encaje
_ESCALA_MAX, _GIRO_MAX = 0.06, 6.0
_FUNDIDO = 12                 # píxeles a cada lado de la costura en los que se mezclan los dos escaneos
_AJUSTE_MAX = 14              # corrección local máxima junto a la costura, en píxeles
_ALCANCE_AJUSTE = 420         # distancia a la que se desvanece esa corrección


def _gris(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _encaje_global(izq: np.ndarray, der: np.ndarray) -> Optional[np.ndarray]:
    """Matriz 2x3 que lleva el escaneo derecho a las coordenadas del izquierdo. None si no comparten dibujo."""
    f = min(1.0, _ALTO_BUSQUEDA / max(izq.shape[0], der.shape[0]))
    x0 = int(izq.shape[1] * (1 - _FRANJA))
    reducir = dict(fx=f, fy=f, interpolation=cv2.INTER_AREA)
    a = cv2.resize(_gris(izq[:, x0:]), None, **reducir)
    b = cv2.resize(_gris(der[:, :int(der.shape[1] * _FRANJA)]), None, **reducir)
    sift = cv2.SIFT_create(6000)
    (pa, da), (pb, db) = sift.detectAndCompute(a, None), sift.detectAndCompute(b, None)
    if da is None or db is None or min(len(da), len(db)) < _PUNTOS_MINIMOS:
        return None
    parejas = [p[0] for p in cv2.BFMatcher().knnMatch(db, da, k=2) if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(parejas) < _PUNTOS_MINIMOS:
        return None
    origen = np.float32([pb[p.queryIdx].pt for p in parejas]) / f
    destino = np.float32([pa[p.trainIdx].pt for p in parejas]) / f + np.float32([x0, 0])
    matriz, validos = cv2.estimateAffinePartial2D(origen, destino, ransacReprojThreshold=0.003 * izq.shape[0],
                                                  maxIters=5000, confidence=0.999)
    if matriz is None:
        return None
    validos = validos.ravel() > 0
    escala = float(np.hypot(matriz[0, 0], matriz[1, 0]))
    giro = float(np.degrees(np.arctan2(matriz[1, 0], matriz[0, 0])))
    # Una trama o un marco pueden coincidir en un solo sitio: se piden puntos repartidos a lo alto, o muchos y casi
    # todos de acuerdo, como en una página negra con un rótulo.
    alturas = destino[validos, 1]
    extension = np.ptp(np.percentile(alturas, (5, 95))) / izq.shape[0] if len(alturas) else 0.0
    repartidos = extension > 0.25 or (extension > 0.06 and len(alturas) >= max(100, 0.5 * len(validos)))
    if validos.sum() < _PUNTOS_MINIMOS or not repartidos or abs(escala - 1) > _ESCALA_MAX or abs(giro) > _GIRO_MAX:
        return None
    if matriz[0, 2] < izq.shape[1] * (1 - _FRANJA) * 0.9:
        return None
    return _sin_escala(origen[validos], destino[validos]) if abs(escala - 1) < 0.004 else matriz


def _sin_escala(origen: np.ndarray, destino: np.ndarray) -> np.ndarray:
    """Giro y desplazamiento. Los dos escaneos suelen tener la misma resolución: una diferencia mínima de escala es
    error de medida, y a lo ancho de la página serían varios píxeles."""
    co, cd = origen.mean(axis=0), destino.mean(axis=0)
    a, b = origen - co, destino - cd
    giro = np.arctan2((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum(), (a * b).sum())
    r = np.array([[np.cos(giro), -np.sin(giro)], [np.sin(giro), np.cos(giro)]])
    return np.column_stack([r, cd - r @ co])


# ---------------------------------------------------------------------------
# Escalón en el pliegue: las dos páginas no son la misma hoja y el dibujo impreso puede quedar más alto en una
# ---------------------------------------------------------------------------
_PLIEGUE_MINIMO = 8.0         # contraste mínimo de la línea del pliegue, en niveles de gris
_ESCALON_MAX = 45             # píxeles
_ESCALON_PARECIDO = 0.35      # parecido entre un lado y otro del pliegue; sin líneas que lo crucen no pasa de 0,15


def _buscar_pliegue(gris: np.ndarray) -> Optional[dict]:
    """La raya que deja el pliegue de arriba abajo en una franja del escaneo: {x a media altura, pendiente, desde, hasta}
    con los límites de la raya. None si no se ve con claridad."""
    alto, ancho = gris.shape
    paso = max(1, alto // 1400)
    borroso = cv2.blur(gris.astype(np.float32), (1, 5))[int(0.04 * alto):int(0.96 * alto):paso]
    filas = len(borroso)
    mejor = None
    for pendiente in np.tan(np.radians(np.arange(-1.2, 1.21, 0.1))):
        matriz = np.float32([[1, pendiente * paso, -pendiente * paso * filas / 2], [0, 1, 0]])
        recto = cv2.warpAffine(borroso, matriz, (ancho, filas), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)
        contraste = np.clip(recto - 0.5 * (np.roll(recto, 9, axis=1) + np.roll(recto, -9, axis=1)), -60, 60)
        raya = np.abs(contraste)
        # Un marco de viñeta solo ocupa una parte de la altura: se puntúan las bandas en las que peor se ve.
        bandas = np.sort(np.stack([np.median(b, axis=0) for b in np.array_split(raya, 16)]), axis=0)
        perfil = bandas[:8].mean(axis=0)
        perfil[:12] = perfil[-12:] = 0
        x = int(perfil.argmax())
        if mejor is None or perfil[x] > mejor[0]:
            mejor = float(perfil[x]), x, float(pendiente), perfil, contraste
    fuerza, x, pendiente, perfil, contraste = mejor
    if fuerza < max(_PLIEGUE_MINIMO, 2.5 * float(np.percentile(perfil[12:-12], 90))):
        return None
    # Junto a la raya el contraste cambia de signo: ahí acaba.
    con_signo = np.median(contraste, axis=0)
    con_signo *= np.sign(con_signo[x])
    desde = hasta = x
    while desde > 0 and con_signo[desde - 1] > 0.12 * fuerza:
        desde -= 1
    while hasta < ancho - 1 and con_signo[hasta + 1] > 0.12 * fuerza:
        hasta += 1
    return {"x": x, "pendiente": pendiente, "desde": desde - 2, "hasta": hasta + 2}


def _medir_escalon(gris: np.ndarray, pliegue: dict) -> Optional[int]:
    """Píxeles que hay que bajar lo que queda a la derecha del pliegue para que las líneas que lo cruzan continúen. None
    si no hay líneas que lo indiquen con claridad."""
    alto = gris.shape[0]
    suave = cv2.GaussianBlur(gris, (3, 3), 0).astype(np.float32)
    filas = np.repeat(np.arange(alto, dtype=np.float32)[:, None], 4, axis=1)
    t = _ESCALON_MAX

    def cambios(x0):
        """Cambios de brillo de arriba abajo, siguiendo el pliegue."""
        xs = (x0 + pliegue["pendiente"] * (filas - alto / 2) + np.arange(4)).astype(np.float32)
        columna = cv2.remap(suave, xs, filas, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).mean(axis=1)
        return np.clip(np.gradient(cv2.GaussianBlur(columna[:, None], (1, 5), 0).ravel()), -25, 25)

    suma, ea, eb = np.zeros(2 * t + 1), 0.0, 0.0
    for d in range(1, 26, 4):
        a, b = cambios(pliegue["desde"] - d - 4)[t:-t], cambios(pliegue["hasta"] + d)
        suma += [a @ b[t - k:len(b) - t - k] for k in range(-t, t + 1)]
        ea, eb = ea + a @ a, eb + b @ b
    notas = suma / np.sqrt(ea * eb + 1e-6)
    mejor = int(notas.argmax())
    resto = np.concatenate([notas[:max(0, mejor - 6)], notas[mejor + 7:]]).max()
    return mejor - t if notas[mejor] >= max(_ESCALON_PARECIDO, 2 * resto) else None


def _medir_cierre(izq: np.ndarray, der: np.ndarray, matriz: np.ndarray) -> Optional[dict]:
    """Cómo cerrar el pliegue para que el dibujo continúe: en los dos escaneos hay que mover igual lo que queda a su
    derecha. None si no se ve el pliegue en ambos o si no hay líneas que lo crucen."""
    x0, x1 = int(izq.shape[1] * (1 - _FRANJA)), int(der.shape[1] * _FRANJA)
    franjas = _gris(izq[:, x0:]), _gris(der[:, :x1])
    pliegues = [_buscar_pliegue(f) for f in franjas]
    if None in pliegues:
        return None
    en_izq = matriz[0, 0] * pliegues[1]["x"] + matriz[0, 1] * der.shape[0] / 2 + matriz[0, 2]
    if abs(en_izq - (pliegues[0]["x"] + x0)) > 0.015 * izq.shape[1]:
        return None
    escalones = [_medir_escalon(f, p) for f, p in zip(franjas, pliegues, strict=True)]
    if None in escalones or abs(escalones[0] - escalones[1]) > 3:
        return None
    # El pliegue se toma del escaneo en que la raya es más estrecha.
    anchos = [p["hasta"] - p["desde"] for p in pliegues]
    cubre = int(anchos[1] <= anchos[0])
    lineas = [(p["desde"] + x, p["pendiente"]) for p, x in zip(pliegues, (x0, 0), strict=True)]
    return {"lineas": lineas, "mover": (-anchos[cubre], round(sum(escalones) / 2)), "cubre": cubre}


def _cerrar_pliegue(img: np.ndarray, linea: tuple, mover: tuple) -> np.ndarray:
    """Mueve lo que queda a la derecha del pliegue, sin remuestrear."""
    alto, ancho = img.shape[:2]
    dx, dy = mover
    movida = cv2.warpAffine(img, np.float32([[1, 0, dx], [0, 1, dy]]), (ancho, alto), flags=cv2.INTER_NEAREST,
                            borderMode=cv2.BORDER_REPLICATE)
    corte = linea[0] + linea[1] * (np.arange(alto) - alto / 2)
    izquierda = np.arange(ancho)[None] < corte[:, None]
    np.copyto(movida, img, where=izquierda[:, :, None])
    _borrar_raya(movida, corte)
    return movida


def _borrar_raya(img: np.ndarray, corte: np.ndarray, r: int = 9) -> None:
    """El hueco no mide lo mismo en toda la altura y puede quedar un hilo de luz. En `r` píxeles a cada lado del corte no
    se deja nada más claro ni más oscuro que lo que hay justo al lado, unas filas arriba o abajo."""
    alto, ancho = img.shape[:2]
    filas = np.arange(alto)[:, None]
    xs = np.clip(np.round(corte).astype(int)[:, None] + np.arange(-r - 4, r + 5), 0, ancho - 1)
    franja = img[filas, xs]
    nucleo = np.ones((2 * r + 1, 1), np.uint8)
    lados = np.concatenate([franja[:, :4], franja[:, -4:]], axis=1)
    claro = cv2.dilate(lados.max(axis=1, keepdims=True), nucleo).reshape(alto, 1, -1)
    oscuro = cv2.erode(lados.min(axis=1, keepdims=True), nucleo).reshape(alto, 1, -1)
    img[filas, xs[:, 4:-4]] = np.clip(franja[:, 4:-4], oscuro, claro)


def _preparados(izq: np.ndarray, der: np.ndarray, cierre: Optional[dict]) -> tuple:
    if not cierre:
        return izq, der
    return tuple(_cerrar_pliegue(img, linea, cierre["mover"]) for img, linea in zip((izq, der), cierre["lineas"], strict=True))


def _camino(coste: np.ndarray) -> np.ndarray:
    """Columna de cada fila por la que cruzar `coste` de arriba abajo con la menor suma."""
    acumulado = coste.copy()
    ancho = coste.shape[1]
    for y in range(1, len(coste)):
        previo = np.pad(acumulado[y - 1], 1, constant_values=np.inf)
        acumulado[y] += np.minimum(np.minimum(previo[:-2] + 0.5, previo[1:-1]), previo[2:] + 0.5)
    x = np.empty(len(coste), int)
    x[-1] = int(acumulado[-1].argmin())
    for y in range(len(coste) - 2, -1, -1):
        a = max(0, x[y + 1] - 1)
        x[y] = a + int(acumulado[y, a:min(ancho, x[y + 1] + 2)].argmin())
    return x


def _costura(a: np.ndarray, b: np.ndarray, conocido: Optional[tuple] = None) -> np.ndarray:
    """Por dónde pasar de un escaneo al otro dentro de la franja común (`a` y `b`, grises ya encajados).

    El pliegue es lo que más difiere de un escaneo a otro. La costura va a un lado, de modo que el pliegue quede en el
    escaneo en el que menos se nota. `conocido`: (columna del pliegue, si se ve mejor en `b`), cuando ya se ha medido."""
    alto, ancho = a.shape
    margen = max(4, min(_FUNDIDO + 2, ancho // 6))
    difiere = cv2.absdiff(cv2.GaussianBlur(a, (5, 5), 0), cv2.GaussianBlur(b, (5, 5), 0)).astype(np.float32)
    filas = slice(alto // 10, alto - alto // 10)
    por_columna = np.convolve(np.percentile(difiere[filas], 60, axis=0), np.ones(5) / 5, mode="same")
    dentro = por_columna[margen:ancho - margen]
    desde, hasta = margen, ancho - margen
    pliegue = margen + int(dentro.argmax())
    if conocido:
        pliegue = int(np.clip(conocido[0], margen, ancho - margen))
    if conocido or dentro.max() > 3 + 3 * np.median(dentro):
        def marca(g):
            t = g[filas][:, max(0, pliegue - 14):pliegue + 15].astype(np.float32)
            return float(np.abs(t - cv2.blur(t, (29, 1))).mean())
        hueco = max(20, int(0.05 * ancho))
        izquierda, derecha = (desde, pliegue - hueco), (pliegue + hueco, hasta)
        preferida, otra = (derecha, izquierda) if (not conocido[1] if conocido else marca(a) <= marca(b)) \
            else (izquierda, derecha)
        minimo = 2 * margen
        elegida = preferida if preferida[1] - preferida[0] >= minimo else otra
        if elegida[1] - elegida[0] >= minimo:
            desde, hasta = elegida
    f = max(1, alto // 1100)
    coste = cv2.resize(difiere[:, desde:hasta], ((hasta - desde + f - 1) // f, (alto + f - 1) // f), interpolation=cv2.INTER_AREA)
    camino = desde + _camino(coste + 1.0) * f
    completo = np.interp(np.arange(alto), np.arange(len(camino)) * f, camino)
    return np.clip(completo, desde, hasta - 1).astype(np.float32)


def _ajuste_local(a: np.ndarray, b: np.ndarray, costura: np.ndarray) -> np.ndarray:
    """(dx, dy) de cada fila: cuánto hay que mover `b` junto a la costura para que el dibujo continúe exacto. El papel
    se curva junto al pliegue y el encaje global se desvía unos píxeles."""
    alto, ancho = a.shape
    medio_alto, medio_ancho = max(30, alto // 60), 45
    filas, medidas = [], []
    for y in range(medio_alto + _AJUSTE_MAX, alto - medio_alto - _AJUSTE_MAX, medio_alto):
        x = int(costura[y])
        x1, x2 = max(_AJUSTE_MAX, x - medio_ancho), min(ancho - _AJUSTE_MAX, x + medio_ancho)
        if x2 - x1 < 24:
            continue
        muestra = a[y - medio_alto:y + medio_alto, x1:x2]
        if muestra.std() < 12:
            continue
        zona = b[y - medio_alto - _AJUSTE_MAX:y + medio_alto + _AJUSTE_MAX, x1 - _AJUSTE_MAX:x2 + _AJUSTE_MAX]
        parecido = cv2.matchTemplate(zona, muestra, cv2.TM_CCOEFF_NORMED)
        _, mejor, _, (px, py) = cv2.minMaxLoc(parecido)
        if mejor > 0.8 and 0 < px < 2 * _AJUSTE_MAX and 0 < py < 2 * _AJUSTE_MAX:
            filas.append(y)
            medidas.append((px - _AJUSTE_MAX, py - _AJUSTE_MAX))
    ajuste = np.zeros((alto, 2), np.float32)
    if len(filas) < 5:
        return ajuste
    medidas = np.float32(medidas)
    # Mediana con las filas de al lado: una coincidencia falsa no arrastra el dibujo.
    suaves = np.stack([np.median(medidas[max(0, i - 2):i + 3], axis=0) for i in range(len(filas))])
    for eje in (0, 1):
        ajuste[:, eje] = np.interp(np.arange(alto), filas, suaves[:, eje])
    return cv2.blur(ajuste, (1, 2 * medio_alto + 1))


def _escalar_a_alto(img: np.ndarray, alto: int) -> np.ndarray:
    h, w = img.shape[:2]
    return img if h == alto else cv2.resize(img, (max(1, round(w * alto / h)), alto),
                                            interpolation=cv2.INTER_AREA if alto < h else cv2.INTER_CUBIC)


def _desfase_bordes(izq: np.ndarray, der: np.ndarray) -> int:
    """Cuánto bajar la página derecha para que las líneas que llegan al borde continúen en la otra. 0 si no está claro."""
    a = cv2.GaussianBlur(izq[:, -10:-2].mean(axis=1), (1, 5), 0).ravel()
    b = cv2.GaussianBlur(der[:, 2:10].mean(axis=1), (1, 5), 0).ravel()
    tope = max(1, int(0.012 * len(a)))
    if min(a.std(), b.std()) < 12:
        return 0
    notas = np.array([np.corrcoef(a[tope:-tope], b[tope - d:len(b) - tope - d])[0, 1] for d in range(-tope, tope + 1)])
    mejor = int(notas.argmax())
    return mejor - tope if notas[mejor] > 0.75 and notas[mejor] > notas[tope] + 0.15 else 0


def _alturas_parecidas(cajas: list, *altos: int) -> list:
    """Si un recorte es mucho más bajo que el otro es que se ha quedado corto (una página negra, por ejemplo): se alarga
    hasta la altura del otro en vez de ampliar la página."""
    normal = max(y2 - y1 for _x1, y1, _x2, y2 in cajas)
    nuevas = []
    for (x1, y1, x2, y2), alto in zip(cajas, altos, strict=True):
        if y2 - y1 < 0.97 * normal:
            y2 = min(alto, y1 + normal)
            y1 = max(0, y2 - normal)
        nuevas.append((x1, y1, x2, y2))
    return nuevas


def medir_union(izq: np.ndarray, der: np.ndarray, solo_solape: bool = False) -> Optional[dict]:
    """Decide cómo encajan dos escaneos ya derechos. El resultado se puede guardar y pasar a `unir`. Con `solo_solape`
    devuelve None si no comparten dibujo, sin medir los bordes."""
    matriz = _encaje_global(izq, der)
    if matriz is None and solo_solape:
        return None
    if matriz is None:
        angulos = [float(deskew_con_motivo(img, "legacy", True)[0]) for img in (izq, der)]
        izq, der = (apply_rotation_angle(img, angulo) for img, angulo in zip((izq, der), angulos, strict=True))
        cajas = [tuple(int(v) for v in recorte_escaneo(img, 0, {})) for img in (izq, der)]
        cajas = _alturas_parecidas(cajas, izq.shape[0], der.shape[0])
        paginas = [img[y1:y2, x1:x2] for img, (x1, y1, x2, y2) in zip((izq, der), cajas, strict=True)]
        alto = max(p.shape[0] for p in paginas)
        return {"solape": False, "angulos": angulos, "cajas": cajas, "alto": alto,
                "desfase": _desfase_bordes(*(_gris(_escalar_a_alto(p, alto)) for p in paginas))}
    cierre = _medir_cierre(izq, der, matriz)
    izq, der = _preparados(izq, der, cierre)
    alto, ancho = izq.shape[:2]
    # La franja común, sin los extremos de los escaneos.
    inicio = int(np.ceil(max(matriz[0, 2], matriz[0, 1] * der.shape[0] + matriz[0, 2]))) + 3
    fin = ancho - 3
    a = _gris(izq[:, inicio:fin])
    movida = matriz.copy()
    movida[0, 2] -= inicio
    b = _gris(cv2.warpAffine(der, movida, (fin - inicio, alto), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
    conocido = None
    if cierre:
        conocido = cierre["lineas"][0][0] - inicio, bool(cierre["cubre"])
    costura = _costura(a, b, conocido)
    with ThreadPoolExecutor(max_workers=2) as hilos:
        papel = list(hilos.map(_borde_papel, (izq, der)))
    return {"solape": True, "cierre": cierre, "matriz": matriz, "costura": costura + inicio, "ajuste": _ajuste_local(a, b, costura),
            "papel": papel, "formas": (izq.shape[:2], der.shape[:2])}


def _fondo(img: np.ndarray) -> tuple:
    """Color del fondo del escáner: el del borde más oscuro."""
    bordes = [img[:8], img[-8:], img[:, :8], img[:, -8:]]
    return tuple(float(v) for v in min((np.median(b.reshape(-1, 3), axis=0) for b in bordes), key=lambda c: c.sum()))


def _lienzo(medida: dict, dx: int, dy: int) -> tuple:
    """(filas añadidas encima del escaneo izquierdo, alto, ancho) de la imagen unida."""
    (alto, ancho), (h, w) = medida["formas"]
    matriz = medida["matriz"]
    esquinas = np.float32([[0, 0], [w, 0], [0, h], [w, h]]) @ matriz[:, :2].T + matriz[:, 2] + np.float32([dx, dy])
    arriba = max(0, int(np.ceil(-esquinas[:, 1].min())))
    return (arriba, max(alto, int(np.ceil(esquinas[:, 1].max()))) + arriba,
            max(ancho, int(np.floor(min(esquinas[1, 0], esquinas[3, 0])))))


def unir(izq: np.ndarray, der: np.ndarray, medida: dict, dx: int = 0, dy: int = 0) -> np.ndarray:
    """Página doble. `dx` y `dy` son el ajuste a mano del escaneo derecho, en píxeles (+ derecha, + abajo)."""
    if not medida["solape"]:
        return _unir_bordes(izq, der, medida, dx, dy)
    izq, der = _preparados(izq, der, medida["cierre"])
    alto, ancho = izq.shape[:2]
    costura = medida["costura"]
    arriba, total, final = _lienzo(medida, dx, dy)
    x0 = max(0, int(costura.min()) - _FUNDIDO)
    derecha, mezcla = _capa_derecha(der, medida, dx, dy, x0)
    lienzo = np.empty((total, final, 3), np.uint8)
    lienzo[:] = _fondo(izq)
    lienzo[arriba:arriba + alto, :ancho] = izq
    zona = lienzo[:, x0:]
    franja = min(zona.shape[1], int(costura.max()) + _FUNDIDO + 2 - x0)
    m = mezcla[:, :franja, None]
    zona[:, :franja] = np.rint(zona[:, :franja] * (1 - m) + derecha[:, :franja] * m).astype(np.uint8)
    zona[:, franja:] = derecha[:, franja:]
    return lienzo


def _capa_derecha(der: np.ndarray, medida: dict, dx: int, dy: int, x0: int) -> tuple:
    """El escaneo derecho en su sitio, desde la columna `x0` de la imagen unida, y cuánto se ve en cada píxel (0..1)."""
    matriz, costura, ajuste = medida["matriz"], medida["costura"], medida["ajuste"]
    arriba, total, final = _lienzo(medida, dx, dy)
    # Coordenadas del escaneo derecho para cada píxel, con la corrección local que se va apagando al alejarse.
    inversa = cv2.invertAffineTransform(matriz)
    filas = np.clip(np.arange(total) - arriba, 0, medida["formas"][0][0] - 1)
    xs = np.arange(x0, final, dtype=np.float32)[None]
    ys = (np.arange(total, dtype=np.float32) - arriba)[:, None]
    peso = np.clip(1 - (xs - costura[filas][:, None]) / _ALCANCE_AJUSTE, 0, 1)
    peso = peso * peso * (3 - 2 * peso)
    px = xs - dx + ajuste[filas, 0][:, None] * peso
    py = ys - dy + ajuste[filas, 1][:, None] * peso
    derecha = cv2.remap(der, (inversa[0, 0] * px + inversa[0, 1] * py + inversa[0, 2]).astype(np.float32),
                        (inversa[1, 0] * px + inversa[1, 1] * py + inversa[1, 2]).astype(np.float32),
                        cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=_fondo(der))
    return derecha, np.clip((xs - costura[filas][:, None]) / (2 * _FUNDIDO) + 0.5, 0, 1)


def capas(izq: np.ndarray, der: np.ndarray, medida: dict, dx: int = 0, dy: int = 0) -> tuple:
    """(izquierda, opacidad de la izquierda, derecha), del tamaño de la imagen unida. Con la izquierda encima de la
    derecha se ve lo mismo que da `unir`; sirven para mover la derecha en el editor sin volver a calcular."""
    if not medida["solape"]:
        return _unir_bordes(izq, der, medida, dx, dy, en_capas=True)
    izq, der = _preparados(izq, der, medida["cierre"])
    alto, ancho = izq.shape[:2]
    arriba, total, final = _lienzo(medida, dx, dy)
    izquierda = np.empty((total, final, 3), np.uint8)
    izquierda[:] = _fondo(izq)
    izquierda[arriba:arriba + alto, :ancho] = izq
    derecha, mezcla = _capa_derecha(der, medida, dx, dy, 0)
    return izquierda, np.rint(255 * (1 - mezcla)).astype(np.uint8), derecha


def _unir_bordes(izq: np.ndarray, der: np.ndarray, medida: dict, dx: int, dy: int, en_capas: bool = False):
    paginas = []
    for img, angulo, (x1, y1, x2, y2) in zip((izq, der), medida["angulos"], medida["cajas"], strict=True):
        paginas.append(_escalar_a_alto(apply_rotation_angle(img, angulo)[y1:y2, x1:x2], medida["alto"]))
    a, b = paginas
    alto, dy = medida["alto"], dy + medida["desfase"]
    dx = max(dx, 1 - min(a.shape[1], b.shape[1]))
    arriba = max(0, -dy)
    lienzo = np.empty((alto + abs(dy), a.shape[1] + b.shape[1] + dx, 3), np.uint8)
    lienzo[:] = np.median(np.concatenate([a[:, -6:].reshape(-1, 3), b[:, :6].reshape(-1, 3)]), axis=0)
    lienzo[arriba + dy:arriba + dy + alto, a.shape[1] + dx:] = b
    # Las tiras que sobresalen por arriba y por abajo al desplazar una página se quitan.
    filas = slice(abs(dy), alto) if abs(dy) < alto // 4 else slice(None)
    derecha = lienzo[filas].copy() if en_capas else None
    lienzo[arriba:arriba + alto, :a.shape[1]] = a
    if not en_capas:
        return lienzo[filas]
    opacidad = np.zeros(lienzo.shape[:2], np.uint8)
    opacidad[arriba:arriba + alto, :a.shape[1]] = 255
    return lienzo[filas], opacidad[filas], derecha


# Diferencia entre las dos páginas, arriba o abajo, que se iguala por la más corta para no dejar una franja de fondo.
_DESIGUAL_MAX = 0.02


def _borde_papel(img: np.ndarray) -> dict:
    """Esquinas del papel en un escaneo suelto, y los lados en los que se ha quitado margen blanco."""
    angulo = float(deskew_con_motivo(img, "legacy", True)[0])
    recta, detalle = apply_rotation_angle(img, angulo), {}
    x1, y1, x2, y2 = recorte_escaneo(recta, 0, detalle)
    esquinas = np.float32([[x1, y1], [x2, y1], [x1, y2], [x2, y2]])
    esquinas = girar_puntos(esquinas, recta.shape, -angulo, img.shape)
    esquinas = np.clip(esquinas, 0, np.float32([img.shape[1], img.shape[0]]))      # sin el relleno del giro
    return {"esquinas": esquinas, "margenes": detalle.get("margenes", set())}


def girar_puntos(puntos: np.ndarray, forma: tuple, angulo: float, nueva: tuple) -> np.ndarray:
    """Dónde quedan unos puntos de una imagen de medidas `forma` al girarla con `apply_rotation_angle`."""
    m = cv2.getRotationMatrix2D((0, 0), angulo, 1.0)[:, :2]
    return (puntos - np.float32([forma[1] / 2, forma[0] / 2])) @ m.T + np.float32([nueva[1] / 2, nueva[0] / 2])


def recorte_unida(unida: np.ndarray, medida: dict, dx: int, dy: int, angulo: float, pad_px: int) -> tuple:
    """Recorte de una página unida y girada `angulo` grados. Los bordes se buscaron en cada escaneo suelto, que es donde
    mejor se ven, y aquí se llevan a su sitio."""
    alto, ancho = unida.shape[:2]
    if not medida["solape"]:
        return (0, 0, ancho, alto)                        # cada página se recortó antes de juntarlas
    arriba, total, final = _lienzo(medida, dx, dy)
    lados = []
    for borde, es_derecha in ((medida["papel"][0], False), (medida["papel"][1], True)):
        p = borde["esquinas"]
        if es_derecha:
            p = p @ medida["matriz"][:, :2].T + medida["matriz"][:, 2] + np.float32([dx, dy])
        p = girar_puntos(p + np.float32([0, arriba]), (total, final), angulo, (alto, ancho))
        pad = {lado: pad_px if lado in borde["margenes"] else 0 for lado in ("izquierda", "arriba", "derecha", "abajo")}
        lados.append((p[[0, 2], 0].max() - pad["izquierda"], p[[0, 1], 1].max() - pad["arriba"],
                      p[[1, 3], 0].min() + pad["derecha"], p[[2, 3], 1].min() + pad["abajo"]))
    izq, der = lados
    tope = _DESIGUAL_MAX * alto
    y1 = max(izq[1], der[1]) if abs(izq[1] - der[1]) <= tope else min(izq[1], der[1])
    y2 = min(izq[3], der[3]) if abs(izq[3] - der[3]) <= tope else max(izq[3], der[3])
    x1, y1 = max(0, int(np.ceil(izq[0]))), max(0, int(np.ceil(y1)))
    x2, y2 = min(ancho, int(der[2])), min(alto, int(y2))
    return (x1, y1, x2, y2) if x2 - x1 > 0.3 * ancho and y2 - y1 > 0.3 * alto else (0, 0, ancho, alto)
