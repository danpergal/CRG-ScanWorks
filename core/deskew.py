import math

import cv2
import numpy as np

from .text_skew import analyze_text_skew


def rotate_initial(img: np.ndarray, mode: str) -> np.ndarray:
    if mode == "90° horario":
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if mode == "90° antihorario":
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if mode == "180°":
        return cv2.rotate(img, cv2.ROTATE_180)
    return img


def _dual_projection_profile_angle(bw_small: np.ndarray) -> float:
    """
    Perfil de proyección ortogonal (horizontal + vertical simultáneo)
    mediante gradiente de energía de filas y columnas con búsqueda multi-escala
    hasta resolución sub-décima (0.05°).
    """
    sh, sw = bw_small.shape
    cx, cy = sw / 2.0, sh / 2.0

    # Recortar un 4% del borde externo para evitar sombras de lomo o tapa del escáner
    mx = max(4, int(sw * 0.04))
    my = max(4, int(sh * 0.04))

    def score_angle(angle: float) -> float:
        M = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
        rot = cv2.warpAffine(
            bw_small, M, (sw, sh),
            flags=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )
        core = rot[my:sh - my, mx:sw - mx]
        if core.size == 0:
            core = rot
        row_sums = core.sum(axis=1).astype(np.float64)
        col_sums = core.sum(axis=0).astype(np.float64)

        # La derivada primera de la proyección captura saltos abruptos de viñetas y renglones
        d_row = np.diff(row_sums)
        d_col = np.diff(col_sums)
        energy = float(np.mean(d_row * d_row) + 0.85 * np.mean(d_col * d_col))
        # Penalización mínima por ángulos extremos para evitar falsos máximos en diagonales
        penalty = 1.0 - 0.0008 * (abs(angle) ** 1.35)
        return energy * penalty

    coarse = np.arange(-12.0, 12.01, 0.8)
    coarse_scores = [score_angle(float(a)) for a in coarse]
    best_c = float(coarse[int(np.argmax(coarse_scores))])

    med_grid = np.arange(best_c - 0.9, best_c + 0.91, 0.15)
    med_scores = [score_angle(float(a)) for a in med_grid]
    best_m = float(med_grid[int(np.argmax(med_scores))])

    fine = np.arange(best_m - 0.25, best_m + 0.251, 0.05)
    fine_scores = np.array([score_angle(float(a)) for a in fine], dtype=np.float64)
    return float(fine[int(np.argmax(fine_scores))])


def _angulo_por_borde(img: np.ndarray):
    """Inclinación (ángulo de corrección) medida en el borde recto del papel sobre el fondo oscuro del escáner.
    Es la referencia más fiable cuando existe: no depende del dibujo. None si ningún lado tiene fondo de
    escáner o el borde no forma una recta clara."""
    h0, w0 = img.shape[:2]
    escala = min(1.0, 1200.0 / max(h0, w0))
    peq = cv2.resize(img, (max(1, int(w0 * escala)), max(1, int(h0 * escala))),
                     interpolation=cv2.INTER_AREA) if escala < 1.0 else img
    g = cv2.cvtColor(peq, cv2.COLOR_BGR2GRAY).astype(np.float32)
    angulos = []
    for lado in ("izquierda", "derecha", "arriba", "abajo"):
        vertical = lado in ("izquierda", "derecha")
        m = g if vertical else g.T                         # recorrer filas buscando el borde en x
        if lado in ("derecha", "abajo"):
            m = m[:, ::-1]
        filo = m[:, 2:8]
        if float(np.median(filo)) > 60 or float(np.std(filo)) > 15:
            continue                                       # ese lado no tiene fondo oscuro de escáner
        umbral = float(np.median(filo)) + 40
        filas = np.arange(int(m.shape[0] * 0.1), int(m.shape[0] * 0.9), 4)
        xs = np.array([np.argmax(m[y] > umbral) for y in filas], np.float32)
        validos = (xs > 2) & (xs < m.shape[1] * 0.25)
        if validos.mean() < 0.6:
            continue
        ys, xs = filas[validos].astype(np.float32), xs[validos]
        pend = orden = 0.0
        for _ in range(2):                                 # recta robusta: se descartan los puntos desviados
            pend, orden = np.polyfit(ys, xs, 1)
            resto = np.abs(xs - (pend * ys + orden))
            buenos = resto <= max(2.0, float(np.median(resto)) * 3)
            if buenos.sum() < 10:
                break
            ys, xs = ys[buenos], xs[buenos]
        if len(xs) < 10 or float(np.median(np.abs(xs - (pend * ys + orden)))) > 1.5:
            continue
        ang = float(np.degrees(np.arctan(pend)))
        if lado in ("derecha", "abajo"):
            ang = -ang
        angulos.append(ang if vertical else -ang)
    if not angulos:
        return None
    return -float(np.median(angulos))


def deskew_con_motivo(img: np.ndarray, method: str, deep_analysis: bool = True) -> tuple[float, str]:
    """(corrección en grados, motivo legible).

    ``legacy`` (geométrico) usa las rectas, la proyección y el borde del papel; ``text``, solo las líneas
    de texto; ``combined``, todo. Ante la duda, ninguno gira la página."""
    method = str(method).lower()
    if method == "none":
        return 0.0, ""
    try:
        if method == "text":
            angulo, motivo = _angulo_por_texto(img)
        else:
            angulo, motivo = _angulo_por_votos(img, deep_analysis, con_texto=method == "combined")
    except Exception as exc:
        angulo, motivo = 0.0, f"error al analizar; no se corrige ({exc})"
    return angulo, motivo


def _angulo_por_texto(img: np.ndarray) -> tuple[float, str]:
    if min(img.shape[:2]) < 20:
        return 0.0, "imagen demasiado pequeña"
    texto = analyze_text_skew(img)
    if texto["reason"] != "ok":
        return 0.0, f"sin líneas de texto fiables; no se corrige ({texto['text_lines']} encontradas)"
    angulo = round(float(texto["angle"]), 2)
    motivo = f"coinciden {texto['consensus_lines']} de {texto['text_lines']} líneas de texto"
    return (0.0 if abs(angulo) < 0.15 else angulo), motivo


def _mascara_tinta(img: np.ndarray, deep_analysis: bool) -> np.ndarray:
    """Máscara de tinta de la imagen reducida, con la iluminación normalizada."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Normalizar iluminación desigual del escáner (illumination flattening)
    max_dim = 1400.0 if deep_analysis else 950.0
    scale = min(1.0, max_dim / max(h, w))
    if scale < 1.0:
        sw = max(16, int(round(w * scale)))
        sh = max(16, int(round(h * scale)))
        gray_s = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        gray_s = gray
        sh, sw = gray_s.shape

    bg_k = max(21, (min(sw, sh) // 18) | 1)
    bg_est = cv2.GaussianBlur(gray_s, (bg_k, bg_k), 0)
    norm_gray = cv2.divide(gray_s, np.maximum(bg_est, 1), scale=255)
    norm_blur = cv2.GaussianBlur(norm_gray, (3, 3), 0)

    bw_otsu = cv2.threshold(norm_blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    if deep_analysis:
        bw_adap = cv2.adaptiveThreshold(
            norm_blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV, blockSize=35, C=11
        )
        bw = cv2.bitwise_and(bw_otsu, bw_adap)
        if cv2.countNonZero(bw) < (sh * sw) * 0.0025:
            bw = bw_otsu
    else:
        bw = bw_otsu

    # Limpieza morfológica suave para eliminar motas de polvo del escáner
    return cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))


def _rectas_largas(img: np.ndarray) -> np.ndarray:
    """Rectas largas de la página: filas (ángulo de corrección, longitud relativa, 1 si es horizontal).
    Se ignoran las del marco de la imagen (bordes del escáner)."""
    gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    escala = min(1.0, 1800.0 / max(gris.shape))
    if escala < 1.0:
        gris = cv2.resize(gris, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    h, w = gris.shape
    segmentos = cv2.createLineSegmentDetector(0).detect(gris)[0]
    filas = []
    for x1, y1, x2, y2 in (segmentos.reshape(-1, 4) if segmentos is not None else ()):
        dx, dy = float(x2 - x1), float(y2 - y1)
        largo = math.hypot(dx, dy) / min(h, w)
        cx, cy = (x1 + x2) / (2 * w), (y1 + y2) / (2 * h)
        if largo < 0.06 or not (0.015 < cx < 0.985 and 0.015 < cy < 0.985):
            continue
        horizontal = abs(dx) >= abs(dy)
        ang = math.degrees(math.atan2(dy, dx) if horizontal else math.atan2(-dx, dy))
        ang = (ang + 90.0) % 180.0 - 90.0
        if abs(ang) <= 13.0:
            filas.append((ang, largo, float(horizontal)))
    return np.array(filas, dtype=np.float64).reshape(-1, 3)


def _moda_rectas(rectas: np.ndarray, radio: float = 0.35):
    """(ángulo más repetido, apoyo, fracción del apoyo total), dando más peso a las rectas largas."""
    ang, peso = rectas[:, 0], rectas[:, 1] ** 1.5
    apoyos = [float(peso[np.abs(ang - c) <= radio].sum()) for c in ang]
    k = int(np.argmax(apoyos))
    cerca = np.abs(ang - ang[k]) <= radio
    return float(np.average(ang[cerca], weights=peso[cerca])), apoyos[k], apoyos[k] / float(peso.sum())


def _decidir_giro(senales: dict) -> tuple[float, str]:
    """Votación de `senales` = {nombre: (ángulo, peso)}. Devuelve (corrección, motivo).

    Gana el grupo de señales que coinciden, con preferencia por los confirmados por dos señales
    independientes. La proyección no cuenta como confirmación: ve los mismos trazos que las rectas, y ambas
    se equivocan juntas con las viñetas inclinadas a propósito. Ante la duda no se gira."""
    def cerca(nombre, centro, tol):
        return abs(senales[nombre][0] - centro) <= (1.0 if nombre == "texto" else tol)

    grupos = []
    for centro, _peso in senales.values():
        miembros = sorted(n for n in senales if cerca(n, centro, 0.5))
        independientes = sum(1 for n in senales if n != "proyección" and cerca(n, centro, 0.9))
        grupos.append((independientes >= 2, sum(senales[n][1] for n in miembros), independientes, miembros))
    if not grupos:
        return 0.0, "sin referencias; no se corrige"
    confirmado, apoyo, independientes, miembros = max(grupos)
    # Las rectas y la proyección son más precisas que el borde del papel y el texto.
    precisas = [n for n in miembros if n in ("horizontales", "verticales", "proyección")] or miembros
    angulo = sum(senales[n][0] * senales[n][1] for n in precisas) / sum(senales[n][1] for n in precisas)
    detalle = ", ".join(f"{n} {a:+.2f}°" for n, (a, _p) in senales.items())
    if apoyo < 1.0 or (len(miembros) < 2 and independientes < 2):
        return 0.0, f"poca evidencia; no se corrige ({detalle})"
    # Las verticales largas engañan menos que las horizontales: bastan con la proyección si nada las contradice.
    verticales_claras = ("verticales" in miembros and "proyección" in miembros and senales["verticales"][1] >= 0.9
                         and not {"borde", "texto"} & set(senales))
    if abs(angulo) > 1.0 and independientes < 2 and not verticales_claras:
        return 0.0, f"giro grande sin confirmar; no se corrige ({detalle})"
    rival = max((g[1] for g in grupos if g[0] == confirmado and not set(g[3]) & set(miembros)), default=0.0)
    if apoyo < 1.3 * rival:
        return 0.0, f"desacuerdo; no se corrige ({detalle})"
    return (0.0 if abs(angulo) < 0.15 else round(angulo, 2)), f"coinciden {', '.join(miembros)} ({detalle})"


def _angulo_por_votos(img: np.ndarray, deep_analysis: bool, con_texto: bool) -> tuple[float, str]:
    """Reúne las rectas horizontales y verticales, la proyección, el borde del papel y el texto, y vota."""
    if min(img.shape[:2]) < 20:
        return 0.0, "imagen demasiado pequeña"
    senales = {}
    rectas = _rectas_largas(img)
    for nombre, tipo in (("horizontales", 1.0), ("verticales", 0.0)):
        grupo = rectas[rectas[:, 2] == tipo]
        if len(grupo):
            ang, apoyo, fraccion = _moda_rectas(grupo)
            if apoyo >= 0.25:
                senales[nombre] = (ang, min(1.0, apoyo / 1.5) * min(1.0, 0.4 + fraccion))
    ang = _dual_projection_profile_angle(_mascara_tinta(img, deep_analysis))
    if abs(ang) < 11.9:                                    # en el extremo de la búsqueda no es un máximo real
        senales["proyección"] = (ang, 0.6)
    borde = _angulo_por_borde(img)
    if borde is not None and abs(borde) <= 10:
        senales["borde"] = (borde, 0.8)
    if con_texto:
        texto = analyze_text_skew(img)
        if texto["reason"] == "ok" and texto["consensus_lines"] >= 5:
            senales["texto"] = (texto["angle"], 0.7 * min(1.0, texto["confidence"] / 0.5))
    return _decidir_giro(senales)


def apply_rotation_angle(img: np.ndarray, angle: float) -> np.ndarray:
    """Gira la imagen ampliando el lienzo para no cortar las esquinas originales.

    El área añadida se rellena con un color estimado a partir de las esquinas
    del escaneo. Ese relleno es exterior a la imagen original y podrá eliminarse
    posteriormente mediante el recorte; nunca sustituye píxeles de la página.
    """
    if abs(angle) < 1e-4:
        return img

    h, w = img.shape[:2]
    rad = np.deg2rad(float(angle))
    cos_a, sin_a = abs(float(np.cos(rad))), abs(float(np.sin(rad)))
    new_w = max(w, int(np.ceil(h * sin_a + w * cos_a)))
    new_h = max(h, int(np.ceil(h * cos_a + w * sin_a)))

    cx, cy = w / 2.0, h / 2.0
    M = cv2.getRotationMatrix2D((cx, cy), float(angle), 1.0)
    M[0, 2] += (new_w - w) / 2.0
    M[1, 2] += (new_h - h) / 2.0

    # Estimar el fondo con muestras pequeñas de las cuatro esquinas. Se usa
    # una mediana para reducir la influencia de motas o trazos aislados.
    patch = max(1, min(24, h // 30 or 1, w // 30 or 1))
    corners = [img[:patch, :patch], img[:patch, -patch:],
               img[-patch:, :patch], img[-patch:, -patch:]]
    samples = np.concatenate([c.reshape(-1, 3) for c in corners], axis=0)
    border_value = tuple(int(round(float(v))) for v in np.median(samples, axis=0))

    return cv2.warpAffine(img, M, (new_w, new_h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=border_value)
