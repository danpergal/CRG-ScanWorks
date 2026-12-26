"""Detecta si una página está tumbada o boca abajo, a partir de sus líneas de texto horizontal.

1. Se buscan líneas de texto en la página tal cual y girada 90°: solo aparecen cuando el texto queda horizontal.
2. Una red pequeña (modelos/orientacion_texto.onnx) mira esas líneas y dice si se leen del derecho o del revés.
Si no hay líneas suficientes o no se ponen de acuerdo, no se decide nada."""
import os
import threading

import cv2
import numpy as np

from .text_skew import text_rows

SIN_GIRAR = "Sin rotación"
AUTOMATICA = "Automática"

_MODELO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modelos", "orientacion_texto.onnx")
_LADOS_MENORES = (1800, 2400)  # tamaños de trabajo; el segundo solo se prueba si con el primero no se decide
_ANCHO_RED, _ALTO_RED = 192, 48
_MAX_LINEAS = 16              # las líneas con más letras bastan para decidir
# Cada línea da la ventaja (en logaritmos, de -4,6 a 4,6) de leerla del derecho frente a leerla del revés.
_VENTAJA_DOS_LINEAS = 3.0     # con solo dos líneas, las dos tienen que ser muy claras
_MEDIA_MINIMA = 1.0           # con más, se pide una media, una suma y un acuerdo entre ellas
_SUMA_MINIMA = 6.0
_ACUERDO_MINIMO = 1.5         # suma dividida por la que darían líneas que opinan al azar
_VENTAJA_MINIMA = 2.0         # cuántas veces más respaldo que la dirección perpendicular
# Dos vistas de cada línea: (margen alrededor, inclinación que se corrige). La segunda ayuda con la letra cursiva.
_VISTAS = ((0.12, 0.0), (0.03, 0.2))

_local = threading.local()    # la red de OpenCV no se puede compartir entre hilos


def _red():
    if not hasattr(_local, "red"):
        # Se lee desde memoria: OpenCV no abre rutas con acentos en Windows.
        _local.red = cv2.dnn.readNetFromONNX(np.fromfile(_MODELO, dtype=np.uint8))
    return _local.red


def _tira(gris: np.ndarray, caja: tuple, margen: float, inclinacion: float) -> np.ndarray:
    """Línea de texto con el tamaño y el contraste que espera la red."""
    x, y, w, h = caja
    m = int(margen * h) + 1
    tira = gris[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
    papel = float(np.percentile(tira, 80))
    tinta = float(np.percentile(tira, 3))
    if inclinacion:
        alto, ancho = tira.shape
        matriz = np.float32([[1, inclinacion, -inclinacion * alto / 2], [0, 1, 0]])
        tira = cv2.warpAffine(tira, matriz, (ancho, alto), borderValue=papel)
    escala = _ALTO_RED / tira.shape[0]
    visible = int(_ANCHO_RED / escala)
    if tira.shape[1] > visible:                           # de una línea larga basta el centro
        sobra = (tira.shape[1] - visible) // 2
        tira = tira[:, sobra:sobra + visible]
    ancho = min(_ANCHO_RED, max(1, round(tira.shape[1] * escala)))
    tira = cv2.resize(tira, (ancho, _ALTO_RED), interpolation=cv2.INTER_AREA).astype(np.float32)
    lienzo = np.zeros((_ALTO_RED, _ANCHO_RED), np.float32)
    lienzo[:, :ancho] = np.clip((tira - tinta) / max(20.0, papel - tinta), 0, 1) * 2 - 1
    return lienzo


def _del_derecho(gris: np.ndarray, caja: tuple, vista: tuple) -> float:
    """Logaritmo de la ventaja de «del derecho» sobre «del revés» para una línea."""
    red = _red()
    red.setInput(np.repeat(_tira(gris, caja, *vista)[None, None], 3, axis=1))
    p = float(np.clip(red.forward().ravel()[0], 0.01, 0.99))
    return float(np.log(p / (1 - p)))


def _leer_lineas(gris: np.ndarray) -> np.ndarray:
    """Para cada línea horizontal, positivo si se lee del derecho y negativo si se lee del revés."""
    filas = [f for f in text_rows(gris) if f["box"][3] < 1.7 * f["height"]]
    filas.sort(key=lambda f: -f["letters"])
    alto, ancho = gris.shape
    vuelta = cv2.rotate(gris, cv2.ROTATE_180)
    votos = []
    for fila in filas[:_MAX_LINEAS]:
        x, y, w, h = fila["box"]
        opuesta = (ancho - x - w, alto - y - h, w, h)
        # Se comparan las dos lecturas de la misma línea para anular la preferencia propia de la red.
        votos.append(np.mean([(_del_derecho(gris, fila["box"], v) - _del_derecho(vuelta, opuesta, v)) / 2
                              for v in _VISTAS]))
    return np.array(votos)


def _sentido(votos: np.ndarray, perpendicular: np.ndarray) -> int:
    """1 si las líneas se leen del derecho, -1 si se leen del revés y 0 si no está claro."""
    suma = float(votos.sum())
    sentido = 1 if suma > 0 else -1
    if len(votos) < 2 or abs(suma) < _VENTAJA_MINIMA * abs(perpendicular.sum()):
        return 0
    if len(votos) == 2:
        return sentido if (votos * sentido).min() >= _VENTAJA_DOS_LINEAS else 0
    acuerdo = abs(suma) / max(1e-6, float(np.sqrt((votos ** 2).sum())))
    clara = abs(suma) >= max(_SUMA_MINIMA, _MEDIA_MINIMA * len(votos)) and acuerdo >= _ACUERDO_MINIMO
    return sentido if clara else 0


def detectar_orientacion(img: np.ndarray) -> tuple[str | None, int]:
    """(giro que pone derecha la página o None si no se sabe, líneas de texto que lo respaldan)."""
    gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    anterior = None
    for lado in _LADOS_MENORES:
        escala = min(1.0, lado / min(gris.shape))
        if escala == anterior:                            # la imagen no da para más detalle
            break
        anterior = escala
        reducida = gris if escala == 1.0 else cv2.resize(gris, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        tal_cual = _leer_lineas(reducida)
        tumbada = _leer_lineas(cv2.rotate(reducida, cv2.ROTATE_90_CLOCKWISE))
        if abs(tal_cual.sum()) >= abs(tumbada.sum()):
            votos, sentido, giros = tal_cual, _sentido(tal_cual, tumbada), (SIN_GIRAR, "180°")
        else:
            votos, sentido, giros = tumbada, _sentido(tumbada, tal_cual), ("90° horario", "90° antihorario")
        if sentido:
            return giros[0] if sentido > 0 else giros[1], int((votos * sentido > 0).sum())
    return None, 0
