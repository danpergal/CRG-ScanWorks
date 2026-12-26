from typing import Optional

import cv2
import numpy as np


def is_nearly_blank_page(img: np.ndarray) -> bool:
    """Detecta únicamente páginas prácticamente uniformes; evita falsos positivos
    en páginas con dibujos pequeños o poco contraste usando umbrales muy estrictos.
    La detección se hace sobre una miniatura para que sea barata.
    """
    if img is None or img.size == 0:
        return False
    h0, w0 = img.shape[:2]
    probe_scale = min(1.0, 1200.0 / max(h0, w0))
    if probe_scale < 1.0:
        probe = cv2.resize(
            img,
            (max(1, int(round(w0 * probe_scale))), max(1, int(round(h0 * probe_scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        probe = img
    gray = cv2.cvtColor(probe, cv2.COLOR_BGR2GRAY) if probe.ndim == 3 else probe
    h, w = gray.shape[:2]

    # En escaneos sobre fondo oscuro, el fondo del escáner no forma parte de
    # la página. Analizarlo junto al papel hacía que una hoja completamente
    # vacía pareciera tener mucho contraste y se procesara como una página
    # normal. Si los bordes permiten localizar la hoja con confianza, medir
    # únicamente su superficie; ante cualquier duda, conservar el análisis
    # conservador del fotograma completo.
    try:
        if probe.ndim == 3:
            page_box = _detect_page_corners_box(probe)
            if page_box != (0, 0, w, h):
                x1, y1, x2, y2 = page_box
                if x2 > x1 and y2 > y1:
                    # El detector conserva un margen de seguridad de pocos píxeles
                    # alrededor del papel. Retirarlo aquí evita confundir ese halo
                    # del escáner con tinta; los lados que coinciden con el marco
                    # original no se contraen.
                    inset = max(2, min(4, int(round(min(h, w) * 0.003))))
                    if x1 > 0: x1 = min(x2, x1 + inset)
                    if y1 > 0: y1 = min(y2, y1 + inset)
                    if x2 < w: x2 = max(x1, x2 - inset)
                    if y2 < h: y2 = max(y1, y2 - inset)
                    if x2 > x1 and y2 > y1:
                        gray = gray[y1:y2, x1:x2]
                        h, w = gray.shape[:2]
    except Exception:
        pass

    scale = min(1.0, 512.0 / max(h, w))
    if scale < 1.0:
        gray = cv2.resize(gray, (max(1, int(round(w * scale))),
                               max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
    # La mediana global tolera una ligera variación de iluminación del papel.
    values = gray.astype(np.int16)
    background = int(np.median(values))
    delta = np.abs(values - background)
    strong = float(np.mean(delta >= 36))
    medium = float(np.mean(delta >= 22))
    p995 = float(np.percentile(delta, 99.5))
    # Un dibujo real, incluso pequeño, suele superar al menos uno de estos
    # límites. Motas aisladas y ruido de escáner quedan por debajo.
    return strong <= 0.00008 and medium <= 0.0005 and p995 <= 24.0


def _detect_page_corners_box(small: np.ndarray) -> tuple[int, int, int, int]:
    """Localiza la superficie física de la hoja, no el dibujo impreso.

    La detección se basa primero en el fondo que realmente toca el perímetro:
    se modelan por separado las cuatro esquinas en Lab, se sigue la conectividad
    de ese fondo hasta el interior y se valida que lo restante forme una región
    grande y coherente. Si el papel y el fondo son indistinguibles (por ejemplo,
    blanco sobre blanco), no se inventa un límite: se devuelve el fotograma entero.
    """
    sh, sw = small.shape[:2]
    full = (0, 0, sw, sh)
    if sh < 32 or sw < 32:
        return full

    # Reducir ruido de escáner sin borrar el borde fino de una hoja.
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab = cv2.GaussianBlur(lab, (5, 5), 0)

    # Modelo robusto de las cuatro esquinas. Se mantienen separadas porque el
    # fondo puede tener iluminación o color distintos en cada esquina.
    patch_w = max(8, int(round(sw * 0.025)))
    patch_h = max(8, int(round(sh * 0.025)))
    corner_patches = (
        lab[:patch_h, :patch_w],
        lab[:patch_h, sw - patch_w:],
        lab[sh - patch_h:, :patch_w],
        lab[sh - patch_h:, sw - patch_w:],
    )
    corner_models = []
    corner_noise = []
    for patch in corner_patches:
        pixels = patch.reshape(-1, 3)
        center = np.median(pixels, axis=0)
        distances = np.linalg.norm(pixels - center[None, :], axis=1)
        corner_models.append(center)
        corner_noise.append(float(np.percentile(distances, 75)))

    # Tolerancia limitada: si se amplía demasiado, el papel blanco puede
    # confundirse con el fondo y la máscara atravesaría la hoja.
    tolerance = float(np.clip(8.0 + np.median(corner_noise) * 2.0, 9.0, 22.0))
    distances = [
        np.linalg.norm(lab - model[None, None, :], axis=2)
        for model in corner_models
    ]
    background_like = (np.min(np.stack(distances, axis=0), axis=0) <= tolerance)
    background_fraction = float(np.mean(background_like))

    # Conservar únicamente las regiones de fondo conectadas físicamente con
    # el marco. Una zona blanca interior aislada no se considera exterior.
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        background_like.astype(np.uint8), connectivity=8
    )
    exterior = np.zeros((sh, sw), dtype=np.uint8)
    min_component = max(20, int(round(sh * sw * 0.00002)))
    for label_id in range(1, count):
        x = int(stats[label_id, cv2.CC_STAT_LEFT])
        y = int(stats[label_id, cv2.CC_STAT_TOP])
        cw = int(stats[label_id, cv2.CC_STAT_WIDTH])
        ch = int(stats[label_id, cv2.CC_STAT_HEIGHT])
        area = int(stats[label_id, cv2.CC_STAT_AREA])
        touches_frame = x == 0 or y == 0 or x + cw >= sw or y + ch >= sh
        if touches_frame and area >= min_component:
            exterior[labels == label_id] = 255

    exterior_fraction = float(np.mean(exterior > 0))
    if exterior_fraction < 0.015 or exterior_fraction > 0.82:
        return full

    # Si hay mucho más fondo parecido al de las esquinas que fondo conectado
    # al perímetro, probablemente la máscara está atravesando zonas blancas de
    # la propia página. Es el caso típico de papel blanco sobre fondo blanco.
    interior_leak = background_fraction - exterior_fraction
    if interior_leak > 0.055:
        return full

    # Cerrar únicamente interrupciones diminutas de la máscara exterior
    # (ruido, grano o pequeños reflejos en el borde).
    close_size = max(3, min(9, int(round(min(sh, sw) * 0.0035)) | 1))
    close_kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (close_size, close_size)
    )
    exterior = cv2.morphologyEx(exterior, cv2.MORPH_CLOSE, close_kernel)

    # El objeto restante debe ser una superficie grande. No se usa el bbox de
    # la tinta: así una ilustración aislada no puede hacerse pasar por la hoja.
    foreground = cv2.bitwise_not(exterior)
    foreground = cv2.morphologyEx(foreground, cv2.MORPH_CLOSE, close_kernel)
    n_fg, _, fg_stats, _ = cv2.connectedComponentsWithStats(
        (foreground > 0).astype(np.uint8), connectivity=8
    )
    candidates = []
    min_page_area = sh * sw * 0.22
    for label_id in range(1, n_fg):
        x = int(fg_stats[label_id, cv2.CC_STAT_LEFT])
        y = int(fg_stats[label_id, cv2.CC_STAT_TOP])
        cw = int(fg_stats[label_id, cv2.CC_STAT_WIDTH])
        ch = int(fg_stats[label_id, cv2.CC_STAT_HEIGHT])
        area = int(fg_stats[label_id, cv2.CC_STAT_AREA])
        if area < min_page_area or cw < sw * 0.48 or ch < sh * 0.48:
            continue
        candidates.append((area, x, y, cw, ch))

    if not candidates:
        return full

    area, x, y, cw, ch = max(candidates, key=lambda item: item[0])
    page_fraction = float(area) / float(sh * sw)
    if page_fraction < 0.22 or cw < sw * 0.50 or ch < sh * 0.50:
        return full

    # Comprobar que hay fondo exterior real en suficientes lados. Si una hoja
    # llega hasta el borde del escaneo, ese lado se conserva sin recortar.
    band = max(3, int(round(min(sh, sw) * 0.012)))
    side_coverage = (
        float(np.mean(exterior[:band, :] > 0)),
        float(np.mean(exterior[sh - band:, :] > 0)),
        float(np.mean(exterior[:, :band] > 0)),
        float(np.mean(exterior[:, sw - band:] > 0)),
    )
    top_ok, bottom_ok, left_ok, right_ok = (value >= 0.62 for value in side_coverage)
    detected_sides = sum((top_ok, bottom_ok, left_ok, right_ok))
    # Dos lados solo bastan si son opuestos: permiten recortar una dimensión
    # sin inventar la posición de los otros dos bordes.
    opposite_pair = (top_ok and bottom_ok) or (left_ok and right_ok)
    if detected_sides < 2 or (detected_sides == 2 and not opposite_pair):
        return full

    # El bbox debe concordar con la geometría de una hoja: no aceptar una
    # región estrecha ni un bloque interior desconectado.
    if cw / float(sw) < 0.50 or ch / float(sh) < 0.50:
        return full

    # Solo se aplica el límite de un lado cuando ese borde está respaldado por
    # fondo exterior conectado. Los lados sin evidencia conservan el marco
    # original, evitando cortar una página que llega hasta el borde del escaneo.
    x1 = x if left_ok else 0
    y1 = y if top_ok else 0
    x2 = x + cw if right_ok else sw
    y2 = y + ch if bottom_ok else sh
    if x2 - x1 < sw * 0.48 or y2 - y1 < sh * 0.48:
        return full
    return (x1, y1, x2, y2)


# ----------------------------------------------------------------------------
# Recorte del fondo del escáner, los márgenes de papel y la página vecina
# Pensado para cómics escaneados página a página sobre un fondo (negro u oscuro): quita el fondo del escáner
# al píxel y, al exportar, la tira de la página de al lado que asoma junto al lomo.
# ----------------------------------------------------------------------------
def _esc_fondo_de(franja: np.ndarray):
    """Color de fondo (mediana) de una franja del borde y cuánto varía."""
    px = franja.reshape(-1, 3).astype(np.float32)
    color = np.median(px, axis=0)
    return color, float(np.median(np.abs(px - color).max(axis=1)))


def _esc_borde_contenido(lineas, desde_el_final: bool, minimo: int = 5) -> int:
    n = len(lineas)
    racha = 0
    for i in (range(n - 1, -1, -1) if desde_el_final else range(n)):
        racha = racha + 1 if lineas[i] else 0
        if racha >= minimo:
            return i + minimo - 1 if desde_el_final else i - minimo + 1
    return n - 1 if desde_el_final else 0


def _esc_borde_papel(gris: np.ndarray, lado: str) -> Optional[int]:
    """Borde del papel en un lado con fondo oscuro de escáner, aunque ahí asomen una mano o el canto del libro.

    Una mano o unas motas solo aclaran parte de la línea; el papel, casi toda. Devuelve la primera línea de papel
    o None si el lado no tiene fondo oscuro o el escalón no es claro (página oscura: mejor no tocarla)."""
    m = gris if lado in ("izquierda", "derecha") else gris.T
    if lado in ("derecha", "abajo"):
        m = m[:, ::-1]
    alto, ancho = m.shape
    m = m[int(alto * 0.1):max(1, int(alto * 0.9))].astype(np.float32)
    if ancho < 40 or float(np.median(m[:, 2:max(4, ancho // 100)])) > 90:
        return None
    # Ni el fondo ni una mano llegan al blanco del papel: si algo de fuera brilla, es un dibujo oscuro impreso.
    brillo = np.maximum.accumulate(np.percentile(m, 99.5, axis=0))
    claras = np.percentile(m, 70, axis=0) > 130
    canto = int(0.03 * ancho) if lado in ("izquierda", "derecha") else 2     # hojas que asoman bajo la página
    for x in range(6, int(ancho * 0.6)):
        if brillo[max(0, x - 2 - canto)] > 190:
            return None
        if claras[x:x + 5].all():
            escalon = m[:, x + 1:x + 4].mean(axis=1) - m[:, x - 5:x - 2].mean(axis=1)
            if float((escalon > 20).mean()) >= 0.5:
                return x if lado in ("izquierda", "arriba") else ancho - x
    return None


def _esc_hoja_vacia(hoja: np.ndarray) -> bool:
    """Hoja sin dibujo ni texto: solo sombras suaves. No hay márgenes que quitar."""
    h, w = hoja.shape
    interior = hoja[int(0.03 * h):int(0.97 * h), int(0.03 * w):int(0.97 * w)]
    if interior.size == 0:
        return False
    fondo = cv2.GaussianBlur(interior, (0, 0), 15)
    return float((cv2.absdiff(interior, fondo) > 25).mean()) < 0.0005


def _esc_una_pasada(small: np.ndarray, previos=None, omitir=()):
    """Recuadro del contenido comparando cada lado con SU propio color de fondo. Un lado con dibujo hasta el
    borde no se toca; un lado solo se vuelve a recortar si su fondo cambió (escáner -> papel)."""
    sh, sw = small.shape[:2]
    suave = cv2.GaussianBlur(small, (5, 5), 0).astype(np.int16)
    f = max(2, int(round(min(sh, sw) * 0.01)))
    g = 3
    lados = {"arriba": suave[g:g + f], "abajo": suave[sh - g - f:sh - g],
             "izquierda": suave[:, g:g + f], "derecha": suave[:, sw - g - f:sw - g]}
    inicial = {"arriba": 0, "abajo": sh, "izquierda": 0, "derecha": sw}
    caja = dict(inicial)
    colores = {}
    for lado, franja in lados.items():
        if lado in omitir:
            continue
        color, variacion = _esc_fondo_de(franja)
        if variacion > 18:
            continue
        if previos is not None and (lado not in previos or np.abs(color - previos[lado]).max() < 40):
            continue
        colores[lado] = color
        contenido = np.abs(suave - color.astype(np.int16)).max(axis=2) > max(16.0, 4.0 * variacion)
        eje = 1 if lado in ("arriba", "abajo") else 0
        al_final = lado in ("abajo", "derecha")
        pos = _esc_borde_contenido(contenido.mean(axis=eje) > 0.02, al_final)
        caja[lado] = pos + 1 if al_final else pos
    movidos = {l: c for l, c in colores.items() if caja[l] != inicial[l]}
    return (caja["izquierda"], caja["arriba"], caja["derecha"], caja["abajo"]), movidos


def _esc_afinar_borde(img: np.ndarray, caja: dict, lado: str, color, inv: float, hacia_dentro: int = 4) -> float:
    """Borde exacto escáner/papel a tamaño real: primera línea (desde fuera) con >60 % de píxeles que no son fondo."""
    h, w = img.shape[:2]
    margen = int(round(6 * inv))
    x1, y1, x2, y2 = (int(round(caja[k])) for k in ("izquierda", "arriba", "derecha", "abajo"))
    c = np.asarray(color, np.int16)
    horizontal = lado in ("arriba", "abajo")
    borde = {"arriba": y1, "abajo": y2, "izquierda": x1, "derecha": x2}[lado]
    a, b = max(0, borde - margen), min(h if horizontal else w, borde + margen)
    banda = img[a:b, max(0, x1):min(w, x2)] if horizontal else img[max(0, y1):min(h, y2), a:b]
    frac = (np.abs(banda.astype(np.int16) - c).max(axis=2) > 24).mean(axis=1 if horizontal else 0)
    desde_fuera = lado in ("arriba", "izquierda")
    for i in (range(len(frac)) if desde_fuera else range(len(frac) - 1, -1, -1)):
        if frac[i] > 0.6:
            return a + i + hacia_dentro if desde_fuera else a + i + 1 - hacia_dentro
    return borde


def _esc_sombra_papel(img: np.ndarray, caja: dict, lado: str, color, hacia_dentro: int = 4):
    """Página oscura sobre fondo oscuro: el color no separa el papel del escáner y el recorte se mete en la página
    hasta el primer dibujo claro. Pero entre el papel y el escáner queda una línea de sombra mucho más oscura que
    ambos (≈6 frente a ≈16). Busca, entre el borde de la imagen y la caja, la sombra más exterior y devuelve el
    borde del papel (justo dentro de la sombra). None si no hay sombra (el papel llega al borde de la imagen)."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = (int(round(caja[k])) for k in ("izquierda", "arriba", "derecha", "abajo"))
    horizontal = lado in ("arriba", "abajo")
    if horizontal:
        a, b = x1 + (x2 - x1) // 5, x2 - (x2 - x1) // 5
        perfil = cv2.cvtColor(img[:, a:b], cv2.COLOR_BGR2GRAY).mean(axis=1) if b - a > 10 else None
    else:
        a, b = y1 + (y2 - y1) // 5, y2 - (y2 - y1) // 5
        perfil = cv2.cvtColor(img[a:b], cv2.COLOR_BGR2GRAY).mean(axis=0) if b - a > 10 else None
    if perfil is None:
        return None
    p = np.convolve(perfil.astype(np.float32), np.ones(5, np.float32) / 5, mode="same")
    n = len(p)
    fondo = float(np.mean(color))
    borde = {"arriba": y1, "abajo": y2, "izquierda": x1, "derecha": x2}[lado]
    desde_fuera = lado in ("arriba", "izquierda")
    posiciones = range(20, borde) if desde_fuera else range(n - 21, borde, -1)
    for i in posiciones:                              # desde el borde de la imagen hacia la caja
        valle = float(p[i - 4:i + 5].mean())
        fuera = p[max(0, i - 45):i - 12] if desde_fuera else p[i + 13:i + 46]
        dentro = p[i + 13:i + 46] if desde_fuera else p[max(0, i - 45):i - 12]
        if len(fuera) < 10 or len(dentro) < 10:
            continue
        f_, d_ = float(fuera.mean()), float(dentro.mean())
        if valle > 0.65 * fondo or (min(f_, d_) - valle) < 0.35 * max(min(f_, d_), 1.0) or d_ > 90:
            continue
        # borde del papel: donde el perfil se recupera hacia dentro de la sombra
        objetivo = valle + 0.7 * (d_ - valle)
        j = i
        paso = 1 if desde_fuera else -1
        while 0 < j < n - 1 and abs(j - i) < 40 and p[j] < objetivo:
            j += paso
        return j + hacia_dentro * paso if desde_fuera else j + 1 + hacia_dentro * paso
    return None


# Hojas de debajo: hasta qué profundidad se buscan (fracción del ancho o alto).
_CANTO_ZONA = 0.13


def _esc_linea_impresa(recto: np.ndarray, x: int) -> bool:
    """¿Lo que hay en la columna x es una línea de tinta sobre el mismo papel (marco de viñeta)? La sombra del canto
    de una hoja es más clara, o separa dos papeles de tono distinto."""
    if x < 8 or x + 8 >= recto.shape[1]:
        return False
    fuera, dentro = recto[:, x - 7:x - 3].max(axis=1), recto[:, x + 4:x + 8].max(axis=1)
    linea = recto[:, x - 3:x + 4].min(axis=1)
    return float(((linea < 95) & (np.minimum(fuera, dentro) - linea > 70)).mean()) > 0.6


def _esc_canto_pagina(img: np.ndarray, caja: dict, lado: str, con_fondo: bool, suelto: bool = False) -> int:
    """Píxeles que ocupan, en un lado del recorte, las hojas del tomo que asoman debajo de la página.

    El canto de una hoja es una recta que cambia de tono de punta a punta del papel. Un marco de viñeta se
    interrumpe en las calles y en los márgenes, así que se puntúan los tramos en los que peor se ve. De todos los
    cantos, el de la página es el más interior. `con_fondo`: en ese lado se ve el fondo del escáner. `suelto`: no se
    ve en ningún lado; entonces solo se busca una tira estrecha y muy clara arriba o abajo."""
    x1, y1, x2, y2 = (int(round(caja[k])) for k in ("izquierda", "arriba", "derecha", "abajo"))
    m = img[max(0, y1):y2, max(0, x1):x2]
    vertical = lado in ("izquierda", "derecha")
    m = m if vertical else m.transpose(1, 0, 2)
    if lado in ("derecha", "abajo"):
        m = m[:, ::-1]
    alto, ancho = m.shape[:2]
    if alto < 400 or ancho < 300:
        return 0
    escala = min(1.0, 2200.0 / alto)
    m = cv2.resize(m[:, :int(_CANTO_ZONA * ancho)], None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    # Grises y azul: en el azul se distinguen dos papeles igual de claros cuando uno amarillea.
    m = np.dstack([cv2.cvtColor(m, cv2.COLOR_BGR2GRAY), m[:, :, 0]]).astype(np.float32)
    h, w = m.shape[:2]
    if con_fondo:
        minimo, desde, hasta = 0.93, 0.004, 1.0
    elif suelto:
        minimo, desde, hasta = 0.95, 0.01, 0.03
    else:
        minimo, desde, hasta = (0.85 if vertical else 0.93), 0.01, 1.0
    primera, ultima = max(3, int(desde * ancho * escala)), int(min(w - 2, hasta * ancho * escala))
    if ultima <= primera:
        return 0
    if ultima + 0.03 * h < w:                             # solo interesa una tira estrecha: el resto no influye
        w = int(ultima + 0.03 * h)
        m = m[:, :w].copy()
    puntos, giros = np.zeros(w, np.float32), np.zeros(w, np.float32)

    def enderezar(angulo, y1=0, y2=h):
        t = float(np.tan(np.radians(angulo)))
        recto = cv2.warpAffine(m[y1:y2], np.array([[1, t, t * (y1 - h / 2)], [0, 1, 0]], np.float32), (w, y2 - y1),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        return cv2.blur(recto, (1, 7))                    # quita el grano sin emborronar el canto

    def puntuar(recto, partes):
        """Media de los seis tramos en los que peor se ve el canto, para cada columna."""
        cambio = np.zeros(recto.shape[:2], np.uint8)
        grises, azul = cv2.split(cv2.absdiff(recto[:, 2:], recto[:, :-2]))
        cambio[:, 1:-1] = cv2.max(grises, azul) > 8
        cambio = cv2.dilate(cambio, np.ones((1, 3), np.uint8))
        tramos = np.vstack([cv2.reduce(trozo, 0, cv2.REDUCE_AVG, dtype=cv2.CV_32F) for trozo in np.array_split(cambio, partes)])
        tramos = cv2.dilate(tramos, np.ones((1, 7), np.uint8))      # el papel se curva un poco
        return np.sort(tramos, axis=0)[:6].mean(axis=0)

    # Seis tramos cualesquiera puntúan igual o mejor que los seis peores: si ni así se llega al mínimo, ese ángulo se
    # descarta mirando solo una cuarta parte de la altura. El 0,04 cubre el redondeo de trabajar por trozos.
    limites = [(t[0], t[-1] + 1) for t in np.array_split(np.arange(h), 24)[1::4]]
    for angulo in np.arange(-1.2, 1.21, 0.1):
        muestra = np.vstack([enderezar(angulo, a, b)[:min(d - c for c, d in limites)] for a, b in limites])
        if puntuar(muestra, 6)[primera:ultima].max() < minimo - 0.04:
            continue
        peores = puntuar(enderezar(angulo), 24)
        mejora = peores > puntos
        puntos[mejora], giros[mejora] = peores[mejora], angulo
    puntos[:primera] = 0
    puntos[ultima:] = 0
    for x in np.flatnonzero(puntos >= minimo)[::-1]:
        if _esc_linea_impresa(enderezar(giros[x])[:, :, 0], int(x)):
            continue
        # Si el canto está algo inclinado, se corta por su punto más interior para que no asome en una esquina.
        desvio = abs(float(np.tan(np.radians(giros[x])))) * h / 2
        return int(round((int(x) + min(desvio, 0.004 * h)) / escala))
    return 0


def _esc_curva_borde(m: np.ndarray, umbral: float, tope: int, validos: np.ndarray) -> Optional[float]:
    """Hasta dónde se mete lo oscuro en el recorte siguiendo el borde del papel, en píxeles. None si no hay borde claro.

    El borde se sigue por tramos con las filas en las que el papel empieza antes: el dibujo negro que llega al borde
    solo puede retrasarlo. Los tramos que se apartan de la curva del papel son dibujo y no cuentan."""
    papel = m > umbral
    papel = papel[:, :-3] & papel[:, 1:-2] & papel[:, 2:-1] & papel[:, 3:]
    inicio = np.where(papel.any(axis=1), papel.argmax(axis=1), tope).astype(np.float32)
    borde = np.array([np.percentile(t, 15) for t in np.array_split(inicio, len(validos))])
    centro = np.linspace(-1, 1, len(borde))
    validos = validos & (borde < 0.9 * tope)
    if validos.sum() < 12 or np.ptp(centro[validos]) < 1.2:
        return None
    curva = np.polyfit(centro[validos], borde[validos], 2)
    for _ in range(4):
        resto = borde - np.polyval(curva, centro)
        nuevos = validos & (resto <= max(0.0025 * len(m), 2.5 * float(np.median(np.abs(resto[validos])))))
        if nuevos.sum() < 12:
            break
        validos = nuevos
        curva = np.polyfit(centro[validos], borde[validos], 2)
    return float(borde[validos].max())


def _esc_resto_negro(gris: np.ndarray, caja: dict, lado: str, fondo: float) -> tuple[int, bool]:
    """Píxeles de cristal negro o de tapa del escáner que quedan entre el recorte y el papel cuando su borde está
    inclinado o curvado, y si el borde se ha visto con claridad."""
    x1, y1, x2, y2 = (int(round(caja[k])) for k in ("izquierda", "arriba", "derecha", "abajo"))
    m = gris[max(0, y1):y2, max(0, x1):x2]
    m = m if lado in ("izquierda", "derecha") else m.T
    if lado in ("derecha", "abajo"):
        m = m[:, ::-1]
    alto, ancho = m.shape
    tope = int(0.03 * ancho)
    if alto < 200 or tope < 8:
        return 0, False
    m = cv2.blur(m[int(0.01 * alto):int(0.99 * alto), :tope + 4], (1, 5))         # a lo largo del borde
    # La tapa del escáner es gris oscura, no negra. Donde la página es clara se distingue con un umbral más alto;
    # si es oscura casi en toda la altura, solo se busca el negro del cristal.
    claros = np.array([np.median(t[:, tope // 2:]) > 170 for t in np.array_split(m, 32)])
    resto = _esc_curva_borde(m, max(fondo + 22, 105), tope, claros)
    claro = resto is not None and resto <= 0.012 * ancho
    if not claro:
        resto = _esc_curva_borde(m, fondo + 22, tope, np.ones(32, bool)) or 0.0
    return (int(np.ceil(resto)) + 3 if resto > 0.25 else 0), claro


def _esc_tira_vecina(gris: np.ndarray, caja: dict, lado: str) -> int:
    """Píxeles de la página de al lado que asoman tras el doblez del lomo, cuando el doblez se ve de punta a punta.

    El doblez es un valle: más oscuro que el papel de ambos lados en toda la altura. Es una prueba muy exigente; los
    dobleces que no se distinguen tan bien se resuelven al exportar comparando páginas (`quitar_paginas_vecinas`)."""
    x1, y1, x2, y2 = (int(round(caja[k])) for k in ("izquierda", "arriba", "derecha", "abajo"))
    m = gris[max(0, y1):y2, max(0, x1):x2]
    if lado == "derecha":
        m = m[:, ::-1]
    alto, ancho = m.shape
    if alto < 700 or ancho < 300:
        return 0
    escala = 700.0 / alto
    m = cv2.resize(m[:, :int(0.07 * ancho)], None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA).astype(np.float32)
    h, w = m.shape
    desde = max(8, int(0.015 * ancho * escala))
    if w - 10 <= desde:
        return 0
    mejor, sitio = 0.0, 0
    for angulo in np.arange(-1.2, 1.21, 0.15):
        t = float(np.tan(np.radians(angulo)))
        recto = cv2.warpAffine(m, np.array([[1, t, -t * h / 2], [0, 1, 0]], np.float32), (w, h),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        recto = cv2.blur(recto, (1, 7))
        valle = (np.minimum(recto[:, :-10], recto[:, 10:]) - recto[:, 5:-5]) > 3
        tramos = np.stack([t_.mean(axis=0) for t_ in np.array_split(valle, 16)]).astype(np.float32)
        tramos = cv2.dilate(tramos, np.ones((1, 3), np.uint8))
        peores = np.sort(tramos, axis=0)[:4].mean(axis=0)
        i = desde - 5 + int(peores[desde - 5:].argmax())
        if peores[i] > mejor:
            mejor, sitio = float(peores[i]), i + 5
    return int(round((sitio + 1) / escala)) if mejor >= 0.93 else 0


# Margen de papel máximo que se quita por lado (fracción del ancho o alto de la hoja).
MARGEN_PAPEL_MAX = 0.15


def recorte_escaneo(img: np.ndarray, pad_px: int = 20, detalle: Optional[dict] = None):
    """Quita el fondo del escáner (al píxel, sin margen) y los márgenes de papel (con `pad_px`)."""
    h, w = img.shape[:2]
    if h < 10 or w < 10:
        return (0, 0, w, h)
    escala = min(1.0, 900.0 / max(h, w))
    small = cv2.resize(img, (max(10, round(w * escala)), max(10, round(h * escala))),
                       interpolation=cv2.INTER_AREA) if escala < 1.0 else img
    sh, sw = small.shape[:2]
    x1, y1, x2, y2 = 0, 0, sw, sh
    previos, ultimo_fondo = None, {}
    gris = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    papel = {lado: _esc_borde_papel(gris, lado) for lado in ("arriba", "abajo", "izquierda", "derecha")}
    papel = {lado: pos for lado, pos in papel.items() if pos is not None}
    for lado in papel:
        franja = {"arriba": small[2:8], "abajo": small[-8:-2], "izquierda": small[:, 2:8], "derecha": small[:, -8:-2]}[lado]
        ultimo_fondo[lado] = _esc_fondo_de(franja)[0]
    x1, y1 = papel.get("izquierda", x1), papel.get("arriba", y1)
    x2, y2 = papel.get("derecha", x2), papel.get("abajo", y2)
    hoja = (x1, y1, x2, y2)
    for _ in range(0 if _esc_hoja_vacia(gris[y1:y2, x1:x2]) else 3):
        trozo = small[y1:y2, x1:x2]
        if trozo.shape[0] < 20 or trozo.shape[1] < 20:
            break
        (a, b, c, d), previos = _esc_una_pasada(trozo, previos, omitir=papel)
        ultimo_fondo.update(previos)
        # Un lado que ya llegó al borde del escáner (fondo oscuro) es el borde del papel: no se recorta además el
        # margen blanco de la página, para que todas midan lo mismo (con eso se quita la página vecina).
        previos = {l: c_ for l, c_ in previos.items() if float(np.mean(c_)) >= 70}
        nx1, ny1, nx2, ny2 = x1 + a, y1 + b, x1 + c, y1 + d
        terminado = not previos or (nx2 - nx1) * (ny2 - ny1) > 0.99 * (x2 - x1) * (y2 - y1)
        x1, y1, x2, y2 = nx1, ny1, nx2, ny2
        if terminado:
            break
    # Un margen de papel enorme es parte de la composición (ilustración a media página, portadilla): se conserva
    # para no cambiar las proporciones de la página.
    tope_x, tope_y = MARGEN_PAPEL_MAX * (hoja[2] - hoja[0]), MARGEN_PAPEL_MAX * (hoja[3] - hoja[1])
    claro = {l for l, c_ in ultimo_fondo.items() if float(np.mean(c_)) >= 70}
    enteros = {l for l, quitado, tope in (("izquierda", x1 - hoja[0], tope_x), ("arriba", y1 - hoja[1], tope_y),
                                          ("derecha", hoja[2] - x2, tope_x), ("abajo", hoja[3] - y2, tope_y))
               if l in claro and quitado > tope}
    x1, y1 = hoja[0] if "izquierda" in enteros else x1, hoja[1] if "arriba" in enteros else y1
    x2, y2 = hoja[2] if "derecha" in enteros else x2, hoja[3] if "abajo" in enteros else y2
    for lado in enteros:
        ultimo_fondo.pop(lado)
    inv = 1.0 / escala
    caja = {"izquierda": x1 * inv, "arriba": y1 * inv, "derecha": x2 * inv, "abajo": y2 * inv}
    for lado in caja:
        color = ultimo_fondo.get(lado)
        if color is not None and float(np.mean(color)) < 70:
            caja[lado] = _esc_afinar_borde(img, caja, lado, color, inv)      # fondo oscuro de escáner
        elif lado in ultimo_fondo:
            caja[lado] += -pad_px if lado in ("izquierda", "arriba") else pad_px
    oscuros, con_sombra = set(), set()
    for lado in caja:
        color = ultimo_fondo.get(lado)
        if color is not None and float(np.mean(color)) < 70:
            oscuros.add(lado)
            papel = _esc_sombra_papel(img, caja, lado, color)
            if papel is not None:
                con_sombra.add(lado)
                if abs(papel - caja[lado]) > max(40, 0.012 * (h if lado in ("arriba", "abajo") else w)):
                    caja[lado] = papel                   # página oscura: el papel llega hasta la sombra
    buscar = [l for l in caja if l not in ultimo_fondo or l in oscuros]        # sin los márgenes de papel ya quitados
    if not oscuros:                                       # puede no ser un tomo sobre el cristal
        buscar = [l for l in buscar if l in ("arriba", "abajo")]
    quitar = {l: _esc_canto_pagina(img, caja, l, l in oscuros, suelto=not oscuros) for l in buscar}
    for lado, px in quitar.items():
        caja[lado] += px if lado in ("izquierda", "arriba") else -px
    gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # El negro del cristal es el lado más oscuro; un lado más claro puede ser una tapa que asoma.
    negros = [float(np.mean(ultimo_fondo[l])) for l in oscuros] or [30.0]
    fondo = min(40.0, max(n for n in negros if n <= min(negros) + 12))
    dudosos = set()
    for lado in caja:
        px, claro = _esc_resto_negro(gris, caja, lado, fondo)
        if lado in oscuros and not claro:
            dudosos.add(lado)
        if not oscuros and px > 0.01 * (w if lado in ("izquierda", "derecha") else h):
            continue                                      # sin fondo de escáner a la vista: dibujo negro a sangre
        caja[lado] += px if lado in ("izquierda", "arriba") else -px
    for lado in ("izquierda", "derecha"):
        px = _esc_tira_vecina(gris, caja, lado)
        caja[lado] += px if lado == "izquierda" else -px
    if detalle is not None:
        a_, b_ = int(caja["arriba"] + 0.2 * (caja["abajo"] - caja["arriba"])), int(caja["abajo"] - 0.2 * (caja["abajo"] - caja["arriba"]))
        perfil_x = cv2.cvtColor(img[max(0, a_):max(a_ + 1, b_)], cv2.COLOR_BGR2GRAY).mean(axis=0).astype(np.float32)
        margenes = {l for l, c_ in ultimo_fondo.items() if float(np.mean(c_)) >= 70}
        detalle.update(margenes=margenes, oscuros=oscuros, con_sombra=con_sombra, dudosos=dudosos, alto_img=h, ancho_img=w,
                       perfil_x=perfil_x, papel=tuple(int(round(v * inv)) for v in hoja), negro=fondo if oscuros else None)
    x1 = max(0, min(w, round(caja["izquierda"])))
    y1 = max(0, min(h, round(caja["arriba"])))
    x2 = max(x1, min(w, round(caja["derecha"])))
    y2 = max(y1, min(h, round(caja["abajo"])))
    if (x2 - x1) < w * 0.3 or (y2 - y1) < h * 0.3:
        return (0, 0, w, h)
    return (int(x1), int(y1), int(x2), int(y2))


def _esc_perfil_pliegue(gris: np.ndarray, exterior: int, lomo_derecha: bool, desde: int, hasta: int):
    """Para cada ancho (desde el borde exterior), cuánto más oscura es esa columna que su entorno en casi toda la
    altura (negativo = más oscura). El doblez del lomo es una línea gris fina; las de viñeta, negras."""
    h, w = gris.shape
    filas = gris[int(h * 0.1):int(h * 0.9):3].astype(np.float32)
    valores = np.full(max(0, hasta - desde + 1), np.nan, np.float32)
    for ancho in range(desde, hasta + 1, 2):
        x = exterior + ancho if lomo_derecha else exterior - ancho
        if x - 8 < 0 or x + 8 >= w:
            continue
        centro = filas[:, x - 1:x + 2].mean(axis=1)
        lados = 0.5 * (filas[:, x - 8:x - 5].mean(axis=1) + filas[:, x + 6:x + 9].mean(axis=1))
        valores[ancho - desde] = float(np.median(centro - lados))
    return valores


def _esc_mejor_pliegue(perfil, base: int, desde: int, hasta: int):
    mejor, ancho_mejor = -3.0, None
    for ancho in range(max(desde, base), hasta + 1):
        i = ancho - base
        if i >= len(perfil) or np.isnan(perfil[i]):
            continue
        if -60 < perfil[i] < mejor:
            mejor, ancho_mejor = float(perfil[i]), ancho
    if ancho_mejor is None or ancho_mejor - desde < 4 or hasta - ancho_mejor < 4:
        return None
    return ancho_mejor


def analizar_lomo(pagina: np.ndarray, caja):
    """Datos de una página para quitar después la vecina: lado del fondo del escáner y perfil del doblez."""
    h, w = pagina.shape[:2]
    x1, y1, x2, y2 = caja
    minimo = max(20, int(w * 0.015))
    fondo_izq, fondo_der = x1 > minimo, w - x2 > minimo
    alto = y2 - y1
    desde, hasta = int(alto * 0.55), int(alto * 0.78)
    gris = cv2.cvtColor(pagina, cv2.COLOR_BGR2GRAY)
    info = {"desde": desde, "hasta": hasta, "lomo_derecha": None, "perfiles": {}, "suelta": fondo_izq and fondo_der}
    if info["suelta"]:
        return info                                       # fondo de escáner a los dos lados: sin página vecina
    if fondo_izq != fondo_der:
        info["lomo_derecha"] = fondo_izq                  # el lomo, en el lado contrario al fondo del escáner
        lados = [fondo_izq]
    else:
        lados = [True, False]                             # se decidirá por la alternancia par/impar
    for lomo_derecha in lados:
        exterior = x1 if lomo_derecha else x2
        info["perfiles"][lomo_derecha] = (exterior, _esc_perfil_pliegue(gris, exterior, lomo_derecha, desde, hasta))
    return info


def quitar_paginas_vecinas(entradas: list) -> Optional[int]:
    """`entradas`: una por página ({"idx", "caja", "lomo"}). Corrige "caja" quitando la tira de la página de al
    lado usando que todas las páginas del cómic miden lo mismo. Devuelve el ancho de referencia, o None si el
    conjunto no parece un libro escaneado abierto (entonces no se toca nada).

    Las ilustraciones a doble página y las piezas de otro tamaño (sobrecubiertas) no tienen página vecina:
    quitarles el sobrante sería cortar el dibujo."""
    def tamano(e):
        x1, y1, x2, y2 = e["caja"]
        return x2 - x1, y2 - y1
    verticales = [e for e in entradas if tamano(e)[0] < tamano(e)[1]]
    if not verticales:
        return None
    alto_normal = float(np.median([tamano(e)[1] for e in verticales]))
    entradas = [e for e in verticales if abs(tamano(e)[1] - alto_normal) <= 0.06 * alto_normal]
    votos = {}
    for e in entradas:
        if e["lomo"]["lomo_derecha"] is not None:
            clave = (e["idx"] % 2, e["lomo"]["lomo_derecha"])
            votos[clave] = votos.get(clave, 0) + 1
    for e in entradas:
        if e["lomo"]["lomo_derecha"] is None and not e["lomo"].get("suelta"):
            a, b = votos.get((e["idx"] % 2, True), 0), votos.get((e["idx"] % 2, False), 0)
            if max(a, b) >= 3 and min(a, b) * 4 <= max(a, b):
                e["lomo"]["lomo_derecha"] = a > b
    # Ancho de referencia: evidencia de TODAS las páginas a cada ancho (el doblez se refuerza; los bordes de
    # viñeta, cada uno en un sitio, se diluyen). Cada página puede variar ±25 px por la curvatura del lomo.
    por_ancho, paginas = {}, 0
    for e in entradas:
        lomo = e["lomo"]
        if lomo["lomo_derecha"] is None or lomo["lomo_derecha"] not in lomo["perfiles"]:
            continue
        paginas += 1
        _, perfil = lomo["perfiles"][lomo["lomo_derecha"]]
        valores = np.where((perfil > -60) & (perfil < 0), perfil, 0.0)
        negra = np.nan_to_num(perfil, nan=0.0) <= -60
        if negra.any():                                   # líneas negras de viñeta y su entorno: fuera
            valores = np.where(np.convolve(negra.astype(np.float32), np.ones(17), mode="same") > 0, 0.0, valores)
        valores = np.where(np.isnan(perfil), np.nan, valores)
        for i in range(len(valores)):
            trozo = valores[max(0, i - 25):i + 26]
            if not np.all(np.isnan(trozo)):
                por_ancho.setdefault(lomo["desde"] + i, []).append(float(np.nanmin(trozo)))
    if paginas < 3:
        return None
    medianas = {a: float(np.median(v)) for a, v in por_ancho.items() if len(v) >= max(3, paginas // 2)}
    if not medianas:
        return None
    referencia = min(medianas, key=medianas.get)
    if medianas[referencia] > -3:
        return None
    margen = max(20, int(referencia * 0.015))
    for e in entradas:
        lomo = e["lomo"]
        x1, y1, x2, y2 = e["caja"]
        if lomo["lomo_derecha"] is None or lomo["lomo_derecha"] not in lomo["perfiles"]:
            continue
        if (x2 - x1) <= referencia + margen:
            continue
        exterior, perfil = lomo["perfiles"][lomo["lomo_derecha"]]
        ancho = _esc_mejor_pliegue(perfil, lomo["desde"], referencia - margen, referencia + margen) or referencia
        if lomo["lomo_derecha"]:
            x2 = exterior + ancho
        else:
            x1 = exterior - ancho
        e["caja"] = (x1, y1, x2, y2)
    return referencia


def igualar_alto_paginas(entradas: list) -> Optional[int]:
    """`entradas`: {"caja", "bordes"} de las páginas de un cómic recortadas automáticamente. Una página oscura
    que llega al borde de la imagen no tiene sombra en ese lado y el recorte se queda corto; como todas miden lo
    mismo, se alarga ese lado hasta el alto normal desde el lado cuyo borde sí se ve. Al revés, si en un lado oscuro no
    se distingue la página de la tapa del escáner, se quita lo que sobra del alto normal. Devuelve el alto de referencia."""
    altos = [e["caja"][3] - e["caja"][1] for e in entradas]
    if len(altos) < 3:
        return None
    referencia = int(np.median(altos))
    for e in entradas:
        x1, y1, x2, y2 = e["caja"]
        b = e["bordes"]
        sobra = y2 - y1 - referencia
        dudosos = [l for l in ("arriba", "abajo") if l in b.get("dudosos", ())]
        if 0 < sobra <= 0.012 * referencia and len(dudosos) == 1:
            e["caja"] = (x1, y1 + sobra, x2, y2) if dudosos[0] == "arriba" else (x1, y1, x2, y2 - sobra)
            continue
        if y2 - y1 >= referencia * 0.985:
            continue
        if {"arriba", "abajo"} & b.get("margenes", set()):
            continue                                      # es más baja porque se le ha quitado margen de papel
        sin_sombra = [l for l in ("arriba", "abajo") if l in b["oscuros"] and l not in b["con_sombra"]]
        if len(sin_sombra) != 1:
            continue                                      # sin un borde fiable desde el que medir
        if sin_sombra[0] == "abajo":
            y2 = min(b["alto_img"], y1 + referencia)
        else:
            y1 = max(0, y2 - referencia)
        e["caja"] = (x1, y1, x2, y2)
    return referencia


def igualar_ancho_sueltas(entradas: list, referencia: Optional[int]):
    """Páginas sin vecina (portada, contraportada: fondo de escáner a los dos lados) con un ancho distinto del de
    las demás porque la página es oscura y se confunde con el fondo: se busca el par de bordes (escalón de brillo
    papel/escáner) separados exactamente por el ancho de referencia, cerca del recorte."""
    if not referencia:
        return
    for e in entradas:
        x1, y1, x2, y2 = e["caja"]
        b = e.get("bordes") or {}
        if not e.get("lomo", {}).get("suelta") or abs((x2 - x1) - referencia) <= referencia * 0.012 \
                or "perfil_x" not in b:
            continue
        p = np.convolve(b["perfil_x"], np.ones(5, np.float32) / 5, mode="same")
        w = len(p)
        if referencia > w:
            continue

        def escalon(x):
            if x < 16 or x > w - 16:
                return 2.0                                # borde de la imagen: el papel puede seguir fuera
            return abs(float(p[x - 14:x - 2].mean()) - float(p[x + 2:x + 14].mean()))

        mejor = None
        desde, hasta = min(x1, x2 - referencia) - 8, max(x1, x2 - referencia) + 8
        for a in range(max(0, desde), min(hasta, w - referencia) + 1):
            for c in range(a + referencia - 8, a + referencia + 9):
                if c > w:
                    continue
                puntos = escalon(a) + escalon(c)
                if mejor is None or puntos > mejor[0]:
                    mejor = (puntos, a, c)
        if mejor and mejor[0] >= 6:
            e["caja"] = (mejor[1], y1, mejor[2], y2)


# Diferencia de altura entre las dos mitades de un escaneo que se quita recortando la más alta. Una diferencia mayor es
# un fallo del recorte o una página distinta, y recortar cortaría dibujo.
ALINEADO_MAX = 0.03


def alinear_mitades(cajas: list, automaticas: list) -> list:
    """Deja las dos mitades de un escaneo con la altura de la más baja, reduciendo la otra alrededor de su centro.
    Nunca amplía una caja ni toca las que se han ajustado a mano. El editor hace lo mismo en recorte.js."""
    if len(cajas) != 2:
        return cajas
    altura = min(y2 - y1 for _x1, y1, _x2, y2 in cajas)
    alineadas = []
    for (x1, y1, x2, y2), automatica in zip(cajas, automaticas, strict=True):
        if automatica and y2 - y1 - altura <= ALINEADO_MAX * (y2 - y1):
            y1 = (y1 + y2 - altura + 1) // 2
            y2 = y1 + altura
        alineadas.append((x1, y1, x2, y2))
    return alineadas


# Diferencia de proporción que se corrige estirando la página en vez de añadirle margen; no se aprecia a simple vista.
ESTIRADO_MAX = 0.03


def _apaisada(caja) -> bool:
    x1, y1, x2, y2 = caja
    return x2 - x1 > y2 - y1


def completar_con_papel(entradas: list) -> None:
    """Devuelve a las páginas más pequeñas que las demás el papel blanco que se les quitó de más, para que todas
    queden a la misma escala. `entradas`: {"caja", "bordes"} de un cómic; verticales y apaisadas van por separado."""
    for apaisada in (False, True):
        grupo = [e for e in entradas if _apaisada(e["caja"]) == apaisada]
        if len(grupo) < 3:
            continue
        cajas = np.array([e["caja"] for e in grupo])
        normal = np.median(cajas[:, 2:] - cajas[:, :2], axis=0)
        for e in grupo:
            caja, papel, margenes = list(e["caja"]), e["bordes"]["papel"], e["bordes"]["margenes"]
            for eje, (antes, despues) in enumerate((("izquierda", "derecha"), ("arriba", "abajo"))):
                falta = int(normal[eje]) - (caja[eje + 2] - caja[eje])
                if falta <= 0:
                    continue
                hay = [max(0, caja[eje] - papel[eje]) if antes in margenes else 0,
                       max(0, papel[eje + 2] - caja[eje + 2]) if despues in margenes else 0]
                falta = min(falta, sum(hay))
                primero = max(falta - hay[1], min(hay[0], falta // 2))
                caja[eje] -= primero
                caja[eje + 2] += falta - primero
            e["caja"] = tuple(int(v) for v in caja)


def tamanos_comunes(tamanos: list) -> dict:
    """{apaisada: (ancho, alto)} al que se igualan las páginas verticales y las apaisadas de un cómic."""
    resultado = {}
    for apaisada in (False, True):
        grupo = np.array([(w, h) for w, h in tamanos if (w > h) == apaisada], dtype=float)
        if not len(grupo):
            continue
        # La mayor altura normal, para no perder detalle; una pieza suelta mucho mayor no agranda las demás.
        alto = grupo[grupo[:, 1] <= 1.06 * np.median(grupo[:, 1]), 1].max()
        ancho = alto * np.median(grupo[:, 0] / grupo[:, 1])
        resultado[apaisada] = (max(1, int(round(ancho))), max(1, int(round(alto))))
    return resultado


def _color_margen(franja: np.ndarray, img: np.ndarray):
    """Color para prolongar un lado: el del propio borde si es liso; si tiene dibujo, el del papel."""
    pixeles = franja.reshape(-1, 3).astype(np.float32)
    color = np.median(pixeles, axis=0)
    if float((np.abs(pixeles - color).max(axis=1) > 12).mean()) < 0.1:
        return color
    muestra = img[::max(1, img.shape[0] // 200), ::max(1, img.shape[1] // 200)].reshape(-1, 3)
    luz = muestra.sum(axis=1)
    return np.median(muestra[luz >= np.percentile(luz, 85)], axis=0)


def ajustar_a_tamano(img: np.ndarray, ancho: int, alto: int) -> np.ndarray:
    """Lleva una página a `ancho` x `alto` sin cortar nada: la estira si la proporción casi coincide y, si no, la
    escala entera y la centra con margen del color del papel."""
    h, w = img.shape[:2]
    if (w, h) == (ancho, alto):
        return img
    if abs((w / h) / (ancho / alto) - 1) <= ESTIRADO_MAX:
        nw, nh = ancho, alto
    else:
        escala = min(ancho / w, alto / h)
        nw, nh = min(ancho, max(1, round(w * escala))), min(alto, max(1, round(h * escala)))
    img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if nh < h else cv2.INTER_CUBIC)
    if (nw, nh) == (ancho, alto):
        return img
    x, y = (ancho - nw) // 2, (alto - nh) // 2
    g = max(4, min(nw, nh) // 50)
    pagina = np.empty((alto, ancho, 3), np.uint8)
    if y or nh < alto:
        pagina[:y] = _color_margen(img[:g], img)
        pagina[y + nh:] = _color_margen(img[-g:], img)
    if x or nw < ancho:
        pagina[:, :x] = _color_margen(img[:, :g], img)
        pagina[:, x + nw:] = _color_margen(img[:, -g:], img)
    pagina[y:y + nh, x:x + nw] = img
    return pagina


# Una página muy baja (un recorte pequeño hecho a mano) no se amplía más que esto: quedaría borrosa y enorme.
AMPLIACION_MAX = 1.25


def ajustar_a_altura(img: np.ndarray, ancho: int, alto: int) -> np.ndarray:
    """Lleva una página a `alto` sin cortarla ni añadirle margen. Si la proporción casi coincide queda también con el
    mismo `ancho`; si no, conserva la suya."""
    h, w = img.shape[:2]
    if alto > AMPLIACION_MAX * h:
        return img
    if abs((w / h) / (ancho / alto) - 1) > ESTIRADO_MAX:
        ancho = max(1, round(w * alto / h))
    if (w, h) == (ancho, alto):
        return img
    return cv2.resize(img, (ancho, alto), interpolation=cv2.INTER_AREA if alto < h else cv2.INTER_CUBIC)


def rellenar_esquinas(pagina: np.ndarray, fondo: float) -> np.ndarray:
    """Pinta del color del papel el triángulo de cristal negro que asoma tras las esquinas redondeadas o dobladas.

    Solo si la mancha es pequeña y está encerrada en la esquina: un dibujo negro a sangre sigue más allá."""
    h, w = pagina.shape[:2]
    n = int(0.03 * min(h, w))
    if n < 12:
        return pagina
    copia = None
    for abajo in (False, True):
        for derecha in (False, True):
            zona = (slice(h - n, h) if abajo else slice(0, n), slice(w - n, w) if derecha else slice(0, n))
            gris = cv2.cvtColor(pagina[zona], cv2.COLOR_BGR2GRAY)
            gris = cv2.flip(gris, (-1 if derecha else 0) if abajo else 1) if abajo or derecha else gris
            oscuro = (cv2.blur(gris, (3, 3)) < fondo + 22).astype(np.uint8)
            if not oscuro[:3, :3].any():
                continue
            _, etiquetas = cv2.connectedComponents(oscuro, connectivity=4)
            en_esquina = np.setdiff1d(np.unique(etiquetas[:3, :3]), [0])
            mancha = np.isin(etiquetas, en_esquina).astype(np.uint8)
            if mancha[-1].any() or mancha[:, -1].any() or mancha.mean() > 0.4 or mancha.sum() < 6:
                continue
            borde = cv2.dilate(mancha, np.ones((5, 5), np.uint8))
            anillo = (cv2.dilate(borde, np.ones((9, 9), np.uint8)) > 0) & (borde == 0)
            if abajo or derecha:
                giro = (-1 if derecha else 0) if abajo else 1
                borde, anillo = cv2.flip(borde, giro), cv2.flip(anillo.astype(np.uint8), giro) > 0
            if copia is None:
                copia = pagina.copy()
            color = np.median(copia[zona][anillo], axis=0)
            if float(np.mean(color)) > fondo + 60:        # al lado hay papel, no más dibujo oscuro
                copia[zona][borde > 0] = color
    return pagina if copia is None else copia
