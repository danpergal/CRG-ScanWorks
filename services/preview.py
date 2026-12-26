import base64
import ntpath
import os
from functools import partial
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np
from fastapi import HTTPException

from core.contrast import SIN_CONTRASTE, aplicar_curva
from core.crop import alinear_mitades, is_nearly_blank_page
from core.deskew import apply_rotation_angle, rotate_initial
from core.io_files import paginas_del_tomo, paginas_tiff
from core.orientation import SIN_GIRAR
from core.spread import _resolve_auto_settings, ajustes_pagina_blanca, angulo_manual, recorte_manual, zonas_pagina
from services.cache import get_cached_image_with_sig
from services.contraste import curva_pagina
from services.export import MISMA_ALTURA
from services.medidas import angulo_automatico, clave_zona, recorte_automatico
from services.orientacion import resolver_giro
from services.rutas import is_within_dir, normalize_path
from services.union import ajustes_union, cargar_capas, cargar_union, leer_union

# Lado mayor de la imagen que se usa mientras se arrastra un control.
LADO_RAPIDO = 1350
LADO_MINIATURA = 420
LADO_CAPAS = 2400               # páginas de una unión mientras se mueven con el ratón


def _ruta_imagen(in_dir: str, rel_path: str) -> str:
    """Ruta completa de una imagen, comprobando que está dentro de la carpeta de entrada."""
    if not (in_dir or "").strip() or not os.path.isdir(normalize_path(in_dir)):
        raise HTTPException(status_code=400, detail="Selecciona una carpeta de entrada válida.")
    in_dir = normalize_path(in_dir)
    no_valida = HTTPException(status_code=400, detail="Ruta de imagen no válida.")
    if not rel_path or "\x00" in rel_path or os.path.isabs(rel_path) or ntpath.isabs(rel_path) or ntpath.splitdrive(rel_path)[0]:
        raise no_valida
    ruta = normalize_path(os.path.join(in_dir, os.path.normpath(rel_path)))
    if not is_within_dir(ruta, in_dir):
        raise no_valida
    return ruta


def _jpeg_base64(img: np.ndarray, calidad: int) -> str:
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), calidad])
    if not ok:
        raise HTTPException(status_code=500, detail="Error codificando la previsualización.")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _componer(partes: dict, escala: float) -> Tuple[np.ndarray, dict]:
    """Junta las partes en una sola imagen. Devuelve también dónde queda cada una, en píxeles del original."""
    alto = max(p.shape[0] for p in partes.values())
    if len(partes) == 1:
        lienzo = next(iter(partes.values()))
    else:
        lienzo = np.full((alto, sum(p.shape[1] for p in partes.values()), 3), 255, dtype=np.uint8)
    zonas, x = {}, 0
    for clave, parte in partes.items():
        h, w = parte.shape[:2]
        y = (alto - h) // 2
        if len(partes) > 1:
            lienzo[y:y + h, x:x + w] = parte
        zonas[clave] = {nombre: int(round(valor / escala)) for nombre, valor in
                        (("width", w), ("height", h), ("display_x", x), ("display_y", y))}
        x += w
    return lienzo, zonas


def _cargar(req: Any) -> Tuple[str, tuple, np.ndarray, Optional[dict]]:
    """(ruta, firma, imagen, encaje) de la página pedida. El encaje es None si no está unida a otra."""
    ruta = _ruta_imagen(req.in_dir, req.rel_path)
    union, encaje = leer_union(req.settings), None
    if union:
        _ruta_imagen(req.in_dir, union["file"])
        img, firma, encaje = cargar_union(
            normalize_path(req.in_dir), os.path.normpath(req.rel_path), {**union, "file": os.path.normpath(union["file"])},
            lambda r: get_cached_image_with_sig(r)[0], recordar=True)
    else:
        img, firma = get_cached_image_with_sig(ruta)
    if img is None or firma is None:
        raise HTTPException(status_code=404, detail="No se pudo cargar la imagen.")
    return ruta, firma, img, encaje


def _preparar(req: Any, img: np.ndarray) -> dict:
    """Decide el giro, la división y el contraste de una página."""
    in_dir, rel_path = normalize_path(req.in_dir), os.path.normpath(req.rel_path)
    ajustes = {"rot": SIN_GIRAR, "pad_px": 20, **req.settings}
    union = leer_union(ajustes)
    if union:
        ajustes = ajustes_union(ajustes)
    en_blanco = is_nearly_blank_page(img)
    if en_blanco:
        ajustes = ajustes_pagina_blanca(ajustes)
    motivo_giro, giro_dudoso = resolver_giro(ajustes, in_dir, rel_path, img, en_blanco)
    rotada = rotate_initial(img, ajustes["rot"])
    detector = _resolve_auto_settings(ajustes, rotada)
    return {"ajustes": ajustes, "en_blanco": en_blanco, "motivo_giro": motivo_giro, "giro_dudoso": giro_dudoso,
            "rotada": rotada, "detector": detector,
            "curva": curva_pagina(in_dir, rel_path, None if union else img, ajustes.get("contrast", SIN_CONTRASTE))}


def _enderezar_partes(ruta: str, firma: tuple, previo: dict, reforzado: bool, escala: float = 1.0,
                      encaje: Optional[dict] = None) -> list:
    """[(clave, imagen enderezada, ángulo automático, motivo, función que da su recorte automático)]"""
    ajustes, partes = previo["ajustes"], []
    for clave, zona in zonas_pagina(previo["rotada"], ajustes):
        clave_cache = clave_zona(ruta, ajustes["rot"], clave, zona, firma)
        automatico, motivo = 0.0, None
        if ajustes.get("deskew"):
            automatico, motivo = angulo_automatico(
                zona, clave_cache, ajustes.get("deskew_method") or "legacy", reforzado)
        if escala < 1.0:
            zona = cv2.resize(zona, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
        # Igual que en la exportación: el ajuste manual se suma al ángulo automático.
        angulo = automatico + angulo_manual(ajustes, clave)
        parte = apply_rotation_angle(zona, angulo)
        recortar = partial(recorte_automatico, parte, clave_cache, angulo, int(ajustes["pad_px"]),
                           encaje if clave == "full" else None)
        partes.append((clave, parte, automatico, motivo, recortar))
    return partes


def _decision(previo: dict) -> Dict[str, Any]:
    """Lo que ha resuelto el modo automático, para que el editor lo guarde en los ajustes de la página."""
    ajustes = previo["ajustes"]
    return {
        "resolved_rot": ajustes["rot"],
        "rot_reason": previo["motivo_giro"],
        "resolved_is_double": ajustes["is_double"],
        "resolved_split_ratio": None if ajustes["is_double"] else float(ajustes.get("split_ratio", 0.5)),
        "detector_info": previo["detector"],
        "is_blank_page": previo["en_blanco"],
    }


def render_preview_image(req: Any) -> Dict[str, Any]:
    """Previsualización de una página (entera, dividida o el escaneo original) para el editor."""
    ruta, firma, img, encaje = _cargar(req)
    if req.original_only:
        return {"image_b64": _jpeg_base64(img, 94), "width": img.shape[1], "height": img.shape[0]}

    previo = _preparar(req, img)
    alto, ancho = previo["rotada"].shape[:2]
    escala = min(1.0, LADO_RAPIDO / max(ancho, alto)) if req.fast_mode else 1.0
    partes, cajas, angulos, motivos = {}, {}, {}, {}
    for clave, parte, angulo, motivo, recortar in _enderezar_partes(ruta, firma, previo, req.deep_analysis, escala, encaje):
        partes[clave], angulos[clave] = parte, angulo
        if motivo is not None:
            motivos[clave] = motivo
        if not req.fast_mode:
            cajas[clave] = list(recortar()[0])

    lienzo, zonas = _componer(partes, escala)
    return {
        **_decision(previo),
        "image_b64": _jpeg_base64(aplicar_curva(lienzo, previo["curva"]), 76 if req.fast_mode else 88),
        "width": int(round(lienzo.shape[1] / escala)),
        "height": int(round(lienzo.shape[0] / escala)),
        "source_width": ancho,
        "auto_boxes": cajas,
        "detected_angles": angulos,
        "deskew_reasons": motivos,
        "zones": zonas,
        "tiff_pages": paginas_tiff(ruta),
        "join": encaje and {"overlap": encaje["solape"], "right_first": encaje["derecha_primero"]},
        "fast_mode": req.fast_mode,
    }


def render_join_layers(req: Any) -> Dict[str, Any]:
    """Las dos páginas de una unión por separado, colocadas y giradas como en la vista previa. La izquierda es
    transparente donde se ve la derecha."""
    union = leer_union(req.settings)
    if not union:
        raise HTTPException(status_code=400, detail="Esta página no está unida a otra.")
    _ruta_imagen(req.in_dir, req.rel_path)
    _ruta_imagen(req.in_dir, union["file"])
    in_dir, rel_path = normalize_path(req.in_dir), os.path.normpath(req.rel_path)
    capas = cargar_capas(in_dir, rel_path, {**union, "file": os.path.normpath(union["file"])},
                         lambda r: get_cached_image_with_sig(r)[0])
    if capas is None:
        raise HTTPException(status_code=404, detail="No se pudo cargar la imagen.")
    escala = min(1.0, LADO_CAPAS / max(capas[0].shape[:2]))
    giro = ajustes_union(req.settings)["rot"]
    curva = curva_pagina(in_dir, rel_path, None, req.settings.get("contrast", SIN_CONTRASTE))
    izquierda, opacidad, derecha = (
        rotate_initial(cv2.resize(c, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA), giro) for c in capas)
    # La opacidad se gira aparte: fuera de la página es transparente.
    alto, ancho = opacidad.shape
    izquierda, derecha = (aplicar_curva(apply_rotation_angle(c, req.angle), curva) for c in (izquierda, derecha))
    h, w = derecha.shape[:2]
    matriz = cv2.getRotationMatrix2D((ancho / 2, alto / 2), req.angle, 1.0)
    matriz[:, 2] += (w - ancho) / 2, (h - alto) / 2
    opacidad = cv2.warpAffine(opacidad, matriz, (w, h), borderValue=0)
    ok, buf = cv2.imencode(".webp", np.dstack([izquierda, opacidad]), [int(cv2.IMWRITE_WEBP_QUALITY), 82])
    if not ok:
        raise HTTPException(status_code=500, detail="Error codificando la previsualización.")
    return {"left_b64": base64.b64encode(buf.tobytes()).decode("ascii"), "right_b64": _jpeg_base64(derecha, 85),
            "width": round(w / escala), "height": round(h / escala)}


def _dudas(previo: dict, ajustes_pedidos: dict, encaje: Optional[dict]) -> list:
    """Lo que el modo automático no ha podido decidir con seguridad en esta página."""
    dudas = []
    if previo["giro_dudoso"]:
        dudas.append("Giro: no hay texto suficiente para saber si está derecha.")
    if encaje and not encaje["solape"]:
        dudas.append("Unión: los dos escaneos no comparten dibujo; se han juntado por el borde.")
    # Al abrir una página, el editor guarda la decisión del detector: sigue en duda mientras nadie la cambie.
    detector = previo["detector"] or ajustes_pedidos.get("detector_info")
    if detector and detector.get("revision_manual") and not previo["en_blanco"]:
        ajustes = previo["ajustes"]
        if ajustes["is_double"] != detector["dividir"] and not ajustes.get("split_ratio_manual"):
            dudas.append("División: el corte entre las dos páginas no está claro." if detector["dividir"] else
                         f"División: se deja entera. Motivo: {(detector.get('motivos') or ['no está clara'])[0]}.")
    return dudas


def render_review_image(req: Any) -> Dict[str, Any]:
    """Miniaturas de las páginas que saldrían de un escaneo, ya recortadas, y sus dudas."""
    ruta, firma, img, encaje = _cargar(req)
    previo = _preparar(req, img)
    ajustes = previo["ajustes"]
    partes, paginas = [], []
    for clave, parte, _angulo, _motivo, recortar in _enderezar_partes(ruta, firma, previo, req.deep_analysis, encaje=encaje):
        alto, ancho = parte.shape[:2]
        manual = recorte_manual(ajustes, clave, ancho, alto)
        caja = manual or (0, 0, ancho, alto)
        if not manual and ajustes.get("crop"):
            caja = recortar()[0]
        partes.append((clave, parte, caja, not manual and bool(ajustes.get("crop"))))
    cajas = [p[2] for p in partes]
    if req.uniform_mode == MISMA_ALTURA:
        cajas = alinear_mitades(cajas, [p[3] for p in partes])
    for (clave, parte, _caja, automatica), (x1, y1, x2, y2) in zip(partes, cajas, strict=True):
        pagina = parte[y1:y2, x1:x2]
        escala = min(1.0, LADO_MINIATURA / max(pagina.shape[:2]))
        mini = cv2.resize(pagina, (max(1, round((x2 - x1) * escala)), max(1, round((y2 - y1) * escala))),
                          interpolation=cv2.INTER_AREA)
        paginas.append({"key": clave, "width": x2 - x1, "height": y2 - y1,
                        "auto_crop": automatica,
                        "image_b64": _jpeg_base64(aplicar_curva(mini, previo["curva"]), 80)})
    tomo = paginas_del_tomo(normalize_path(req.in_dir), os.path.normpath(req.rel_path))
    return {**_decision(previo), "pages": paginas, "doubts": _dudas(previo, req.settings, encaje), "comic": tomo[0]}
