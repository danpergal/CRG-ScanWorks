"""Ajuste de contraste: el papel pasa a blanco y la tinta a negro, sin tocar los tonos por separado.

Cada escaneo tiene dos tonos dominantes, el del papel y el de la tinta. Se miden y se estira la escala entre ellos.
Las páginas a color reciben la mitad del ajuste y, si el papel es de color, no se aclara."""
import cv2
import numpy as np

SIN_CONTRASTE = "Desactivado"
INTENSIDADES = {"Suave": 0.5, "Medio": 0.8, "Fuerte": 1.1}

_ZONA_CENTRAL = 0.15          # se descarta este borde: puede ser el cristal del escáner
_TINTA_MAXIMA = 110
_PAPEL_MINIMO = 150
_MASA_MINIMA = 0.02           # parte de la página que tiene que tener un tono para darlo por bueno
_CROMA = 12                   # distancia de color al papel a partir de la que un punto es de color
_PARTE_COLOR = 0.05           # con más puntos de color que esto, la página es a color
_PAPEL_BLANCO = 235           # un papel más oscuro que esto en una página a color es un fondo de color
_DESVIO_TINTA, _DESVIO_PAPEL = 20, 15   # lo que una página puede apartarse de su tomo
_GRANO_PAPEL = 8              # el grano del papel queda por debajo de su tono dominante


def medir_tonos(img: np.ndarray) -> dict:
    """{"tinta", "papel": tono 0-255 o None si no se distingue, "color": bool}."""
    alto, ancho = img.shape[:2]
    y, x = int(alto * _ZONA_CENTRAL), int(ancho * _ZONA_CENTRAL)
    centro = img[y:alto - y or None, x:ancho - x or None]
    paso = max(1, min(centro.shape[:2]) // 900)
    # Se toman puntos sueltos en vez de reducir: al reducir, la línea fina se mezcla con el papel.
    gris = cv2.cvtColor(centro[::paso, ::paso].copy(), cv2.COLOR_BGR2GRAY)
    cuenta = np.bincount(gris.ravel(), minlength=256) / gris.size
    suave = np.convolve(cuenta, np.ones(5) / 5, "same")

    def dominante(desde, hasta):
        tono = desde + int(np.argmax(suave[desde:hasta]))
        return tono if cuenta[max(0, tono - 10):tono + 11].sum() >= _MASA_MINIMA else None

    escala = min(1.0, 500 / min(centro.shape[:2]))
    pequena = cv2.resize(centro, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(pequena.astype(np.float32) / 255, cv2.COLOR_BGR2Lab)
    croma = np.hypot(*(lab[..., c] - np.median(lab[..., c]) for c in (1, 2)))
    return {"tinta": dominante(0, _TINTA_MAXIMA), "papel": dominante(_PAPEL_MINIMO, 256),
            "color": bool((croma > _CROMA).mean() > _PARTE_COLOR)}


def referencia_tomo(medidas: list) -> dict:
    """Tonos habituales de las páginas en blanco y negro de un tomo (None si no hay)."""
    def mediana(clave):
        valores = [m[clave] for m in medidas if not m["color"] and m[clave] is not None]
        return float(np.median(valores)) if valores else None
    return {"tinta": mediana("tinta"), "papel": mediana("papel")}


def curva_contraste(tonos: dict, referencia: dict, intensidad: str) -> np.ndarray | None:
    """Tabla de 256 tonos que aplica el ajuste. None si no hay nada que cambiar."""
    fuerza = INTENSIDADES.get(intensidad, 0.0)
    if not fuerza:
        return None

    def cerca(clave, desvio):
        propio, habitual = tonos[clave], referencia[clave]
        if tonos["color"] or habitual is None:
            return propio
        return habitual if propio is None or abs(propio - habitual) > desvio else propio
    tinta, papel = cerca("tinta", _DESVIO_TINTA), cerca("papel", _DESVIO_PAPEL)
    if tonos["color"]:
        fuerza /= 2
        if papel is not None and papel < _PAPEL_BLANCO:
            papel = None
    if (tinta is None or tinta < 5) and (papel is None or papel > 251):      # ya va de negro a blanco
        return None
    negro = 0.0 if tinta is None else tinta * fuerza
    blanco = 255.0 if papel is None else 255 - (255 - (papel - _GRANO_PAPEL)) * fuerza
    return np.clip((np.arange(256) - negro) * 255 / (blanco - negro), 0, 255).round().astype(np.uint8)


def aplicar_curva(img: np.ndarray, curva: np.ndarray | None) -> np.ndarray:
    return img if curva is None else cv2.LUT(img, curva)
