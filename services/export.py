import contextlib
import json
import os
import re
import shutil
import traceback
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from typing import Any, Callable, Iterable, List, Optional

from core.contrast import aplicar_curva
from core.crop import (
    ajustar_a_altura,
    ajustar_a_tamano,
    alinear_mitades,
    analizar_lomo,
    completar_con_papel,
    igualar_alto_paginas,
    igualar_ancho_sueltas,
    is_nearly_blank_page,
    quitar_paginas_vecinas,
    rellenar_esquinas,
    tamanos_comunes,
)
from core.deskew import rotate_initial
from core.io_files import (
    _imread_unicode,
    _nombre_cbz,
    _output_names_for_sources,
    agrupar_por_comic,
    build_cbz,
    metadatos_imagen,
    paginas_tiff,
    reemplazar,
    save_jpeg,
    save_jpeg_target_size,
)
from core.orientation import SIN_GIRAR
from core.spread import _partes_pagina, _resolve_auto_settings, ajustes_pagina_blanca, angulo_manual, zonas_pagina
from services.checkpoint import CHECKPOINT_SCHEMA, checkpoint_path, save_checkpoint, source_fingerprints
from services.contraste import curva_pagina
from services.medidas import angulo_automatico, clave_zona, recorte_automatico
from services.orientacion import resolver_giro
from services.recursos import trabajadores
from services.rutas import normalize_path, path_key
from services.union import ajustes_union, cargar_union, leer_union, uniones_validas

SIN_IGUALAR = "Desactivado"
CON_MARGEN = "Igualar"            # mismo ancho y alto, con margen del color del papel si hace falta
MISMA_ALTURA = "Alturas"          # misma altura, sin añadir nada


def export_settings(req: Any, rel_path: str, por_archivo: dict) -> dict:
    """Ajustes de una página: los de la previsualización (por nombre de archivo) o los generales."""
    propios = por_archivo.get(rel_path)
    if propios is not None:
        return {"pad_px": req.pad_px, "deskew_method": req.deskew_method, "contrast": req.contrast, **propios}
    return {
        "rot": req.rot_mode,
        "deskew": req.do_deskew,
        "deskew_method": req.deskew_method,
        "crop": req.do_crop,
        "is_double": req.default_is_double,
        "pad_px": req.pad_px,
        "contrast": req.contrast,
    }


def destinos_exportacion(req: Any, files: list) -> list:
    """Dónde va cada cómic: [(archivos [(idx, rel_path)], carpeta de las páginas, nombre del .cbz o None)]."""
    grupos = agrupar_por_comic(files) if req.make_cbz else []
    if len(grupos) > 1:
        return [(lista, os.path.join(req.out_dir, nombre), nombre) for nombre, lista in grupos]
    return [(list(enumerate(files)), req.out_dir, req.cbz_name if req.make_cbz else None)]


def comprobar_originales_a_salvo(req: Any, destinos: list) -> None:
    """Lanza ValueError si alguna carpeta final es la de los originales o está dentro de ella. La única
    excepción es «Procesadas», que nunca se lee como entrada."""
    entrada = path_key(req.in_dir)
    procesadas = os.path.join(entrada, os.path.normcase("Procesadas"))
    for _archivos, carpeta, _cbz in destinos:
        actual = destino = path_key(carpeta)
        dentro = protegida = False
        while True:
            if actual.casefold() == procesadas.casefold():
                protegida = True
            if actual == entrada or (os.path.exists(actual) and os.path.samefile(actual, entrada)):
                dentro = True
                break
            padre = os.path.dirname(actual)
            if padre == actual:
                break
            actual = padre
        if dentro and not protegida:
            raise ValueError(
                f"Los resultados se guardarían en «{destino}», que es la carpeta de los originales, y podrían "
                "sobrescribirlos. Elige otra carpeta de salida, por ejemplo la subcarpeta «Procesadas»."
            )


def limpiar_salidas_obsoletas(
    carpeta: str,
    rel_path: str,
    output_names: list,
    all_files: list,
    nombres_plan_destino: set,
) -> list:
    """Borra la salida anterior de ESTA fuente que ya no forma parte del plan."""
    stem = os.path.splitext(os.path.basename(rel_path))[0]
    familia = {f"{stem}.jpg", f"{stem}_1.jpg", f"{stem}_2.jpg"}
    tallos_familia = {stem.casefold(), f"{stem}_1".casefold(), f"{stem}_2".casefold()}
    otros_tallos = {
        os.path.splitext(os.path.basename(f))[0].casefold()
        for f in all_files if f != rel_path
    }
    if otros_tallos & tallos_familia:
        return []
    actuales = {n.casefold() for n in output_names}
    del_plan = {n.casefold() for n in nombres_plan_destino}
    borrados = []
    for nombre in sorted(familia):
        if nombre.casefold() in actuales or nombre.casefold() in del_plan:
            continue
        ruta = os.path.join(carpeta, nombre)
        if os.path.isfile(ruta):
            os.remove(ruta)
            borrados.append(nombre)
    return borrados


class _Pausa(Exception):
    """El usuario ha detenido el trabajo; se puede reanudar desde el último punto confirmado."""


def _en_paralelo(funcion: Callable, elementos: Iterable, cancelado: Callable[[], bool], hilos_max: int):
    """Aplica `funcion` a varios elementos a la vez y entrega (elemento, resultado) en orden, sin adelantar más
    trabajo del que cabe en los hilos. Al cerrarlo espera a los que estén en marcha."""
    pendientes: deque = deque()
    with ThreadPoolExecutor(max_workers=hilos_max) as hilos:
        try:
            for elemento in elementos:
                if cancelado():
                    break
                pendientes.append((elemento, hilos.submit(funcion, elemento)))
                if len(pendientes) > hilos_max:
                    hecho, futuro = pendientes.popleft()
                    yield hecho, futuro.result()
            while pendientes:
                hecho, futuro = pendientes.popleft()
                yield hecho, futuro.result()
        finally:
            for _elemento, futuro in pendientes:
                futuro.cancel()


class Exportacion:
    """Un trabajo de exportación reanudable.

    Cada cómic se recorre dos veces: primero se miden todas sus páginas (las de un tomo se ayudan entre sí para
    acertar el recorte) y después se guardan. Los JPG se escriben con un nombre temporal y se renombran al confirmar
    la imagen en el punto de reanudación. Al reanudar se vuelve a medir, pero no se repite lo ya confirmado."""

    def __init__(self, req: Any, files: list, checkpoint: Optional[dict], cancel_event: Any, set_job: Callable[..., None]):
        self.req, self.files = req, files
        self.reanudado = checkpoint is not None
        self.cancel_event, self.set_job = cancel_event, set_job
        self.cp_path = checkpoint_path(req.out_dir)
        self.por_archivo = {
            v["file"]: v for v in (req.page_settings or {}).values() if isinstance(v, dict) and v.get("file")
        }
        self.uniones = uniones_validas(files, self.por_archivo)
        self.absorbidas = set(self.uniones.values())      # salen dentro de la página a la que se han unido
        grupos = agrupar_por_comic(files)
        self.separar = req.make_cbz and len(grupos) > 1
        self.destinos = destinos_exportacion(req, files) if self.separar else [
            (lista, req.out_dir, None) for _nombre, lista in grupos
        ]
        # Se repite aquí para cubrir también los trabajos reanudados.
        comprobar_originales_a_salvo(req, self.destinos)
        self.checkpoint = self._abrir_checkpoint(checkpoint)
        self.hilos = trabajadores(req.in_dir, files)
        self.medidos = 0
        self.nombres_usados: dict = {}
        self.temporales: set = set()
        self.varias_paginas: set = set()
        self.giradas: set = set()

    # --- Punto de reanudación -------------------------------------------------
    def _abrir_checkpoint(self, anterior: Optional[dict]) -> dict:
        huellas = source_fingerprints(self.req.in_dir, self.files)
        if anterior is None:
            return {
                "schema": CHECKPOINT_SCHEMA,
                "request": self.req.model_dump(),
                "in_dir": self.req.in_dir,
                "out_dir": self.req.out_dir,
                "files": self.files,
                "fingerprints": huellas,
                "processed_by_dest": {},
                "exported_by_dest": {},
                "unreadable_by_dest": {},
                "cbz_completed_dest": [],
                "status": "running",
            }
        if anterior.get("files") != self.files:
            raise RuntimeError("La lista de imágenes ha cambiado. No es seguro reanudar este trabajo.")
        if anterior.get("fingerprints") != huellas:
            raise RuntimeError("Una o más imágenes originales han cambiado desde la interrupción. No se puede reanudar con seguridad.")
        anterior["status"] = "running"
        return anterior

    def _guardar(self) -> None:
        save_checkpoint(self.cp_path, self.checkpoint)

    def _lista(self, seccion: str, destino: str) -> list:
        return self.checkpoint[seccion].setdefault(destino, [])

    def _clave_destino(self, carpeta: str) -> str:
        return os.path.relpath(carpeta, self.req.out_dir).replace(os.sep, "/")

    def _comprobar_pausa(self) -> None:
        if self.cancel_event.is_set():
            raise _Pausa()

    # --- Trabajo completo -----------------------------------------------------
    def ejecutar(self) -> None:
        self._guardar()
        self._borrar_temporales_antiguos()
        try:
            for archivos, carpeta, _cbz in self.destinos:
                self._exportar_comic(archivos, carpeta)
            self._comprobar_pausa()
            cbzs = self._empaquetar() if self.req.make_cbz else []
            if self.req.make_cbz and not self.req.keep_jpgs:
                self._borrar_jpg()
        except _Pausa:
            self.checkpoint["status"] = "paused"
            self._guardar()
            self.set_job(running=False, status="Detenido. El trabajo puede reanudarse.", done=True, error=None, paused=True)
            return
        finally:
            for ruta in self.temporales:
                with contextlib.suppress(OSError):
                    os.remove(ruta)
        with contextlib.suppress(OSError):
            os.remove(self.cp_path)
        self.set_job(running=False, progress=1.0, status=self._resumen(cbzs), done=True, error=None, paused=False)

    def _borrar_temporales_antiguos(self) -> None:
        """Restos de un trabajo que se cortó de golpe."""
        for raiz, _carpetas, nombres in os.walk(self.req.out_dir):
            for nombre in nombres:
                if re.fullmatch(r".+\.(jpg\.[0-9a-f]{32}\.tmp\.jpg|cbz\.[0-9a-f]{32}\.tmp)", nombre, re.I):
                    with contextlib.suppress(OSError):
                        os.remove(os.path.join(raiz, nombre))

    def _resumen(self, cbzs: list) -> str:
        def lista(nombres, maximo):
            return ", ".join(nombres[:maximo]) + ("…" if len(nombres) > maximo else "")
        exportadas = sum(len(v) for v in self.checkpoint["exported_by_dest"].values())
        texto = f"Completado. {exportadas} páginas."
        if cbzs:
            texto += f" CBZ: {lista(cbzs, 4)}."
        if self.giradas:
            texto += f" Giradas automáticamente: {len(self.giradas)} ({lista(sorted(self.giradas), 5)})."
        ilegibles = sorted({f for grupo in self.checkpoint["unreadable_by_dest"].values() for f in grupo})
        if self.uniones:
            texto += f" Páginas unidas: {len(self.uniones)} ({lista(sorted(self.uniones), 5)})."
        if ilegibles:
            texto += f" AVISO: {len(ilegibles)} archivo(s) no se pudieron leer y no se exportaron: {lista(ilegibles, 5)}."
        if self.varias_paginas:
            texto += (f" AVISO: {len(self.varias_paginas)} TIFF con varias páginas; solo se ha usado la primera: "
                      f"{lista(sorted(self.varias_paginas), 5)}.")
        return texto

    # --- Páginas de un cómic --------------------------------------------------
    def _exportar_comic(self, archivos: list, carpeta: str) -> None:
        os.makedirs(carpeta, exist_ok=True)
        destino = self._clave_destino(carpeta)
        prefijo = f"{os.path.basename(carpeta)}: " if self.separar else ""
        inicio = self.medidos
        medidas = self._medir_comic(archivos, destino, inicio)
        plan = [entrada for medida in medidas.values() for entrada in medida["entradas"]]
        self._ajustar_recortes(plan, prefijo)
        tamanos = {}
        if self.req.uniform_mode != SIN_IGUALAR:
            tamanos = tamanos_comunes([(x2 - x1, y2 - y1) for x1, y1, x2, y2 in (e["caja"] for e in plan)])
        rutas = [rel for _idx, rel in archivos]
        nombres = _output_names_for_sources(plan, rutas, used_names=self.nombres_usados.setdefault(destino, set()))
        nombres_plan = {n for grupo in nombres.values() for n in grupo}

        procesados = set(self._lista("processed_by_dest", destino))
        pendientes = [rel for rel in rutas if rel not in procesados and medidas[rel]["entradas"]]
        n, hechos = len(rutas), len(rutas) - len(pendientes)

        def guardar(rel):
            return self._guardar_imagen(rel, medidas[rel], tamanos, carpeta, nombres[rel])

        with contextlib.closing(_en_paralelo(guardar, pendientes, self.cancel_event.is_set, self.hilos)) as resultados:
            for rel, guardadas in resultados:
                if guardadas is None:
                    self._anotar_ilegible(rel, destino)
                else:
                    for temporal, nombre in guardadas:
                        reemplazar(temporal, os.path.join(carpeta, nombre))
                        self.temporales.discard(temporal)
                    self._lista("exported_by_dest", destino).extend(nombre for _temporal, nombre in guardadas)
                    if self.req.overwrite and not self.reanudado:
                        limpiar_salidas_obsoletas(carpeta, rel, nombres[rel], self.files, nombres_plan)
                self._lista("processed_by_dest", destino).append(rel)
                self._guardar()
                hechos += 1
                self.set_job(
                    progress=min(0.99, (inicio + 0.45 * n + 0.55 * hechos) / len(self.files)),
                    status=f"{prefijo}guardando ({hechos}/{n} imágenes)",
                )
        if self.req.overwrite and not self.reanudado:
            for rel in self.absorbidas.intersection(rutas):
                limpiar_salidas_obsoletas(carpeta, rel, [], self.files, nombres_plan)
        self._comprobar_pausa()

    def _anotar_ilegible(self, rel: str, destino: str) -> None:
        ilegibles = self._lista("unreadable_by_dest", destino)
        for nombre in filter(None, (rel, self.uniones.get(rel))):
            if nombre not in ilegibles:
                ilegibles.append(nombre)
                self._guardar()

    def _leer(self, rel: str) -> tuple:
        """(imagen, firma, encaje) de una página, ya unida a la otra si es una doble escaneada en dos veces."""
        ruta = os.path.join(self.req.in_dir, rel)
        if rel not in self.uniones:
            return _imread_unicode(ruta), None, None
        union = {**leer_union(self.por_archivo[rel]), "file": self.uniones[rel]}
        return cargar_union(self.req.in_dir, rel, union, _imread_unicode)

    def _medir_comic(self, archivos: list, destino: str, inicio: int) -> dict:
        medidas = {}
        with contextlib.closing(_en_paralelo(self._medir_imagen, list(enumerate(archivos)), self.cancel_event.is_set, self.hilos)) as resultados:
            for (pos, (_idx, rel)), medida in resultados:
                self.medidos += 1
                nota = ""
                if medida is None:
                    self._anotar_ilegible(rel, destino)
                    medida, nota = {"entradas": []}, " (no se puede leer; se omitirá)"
                elif medida["en_blanco"]:
                    nota = " (página en blanco)"
                medidas[rel] = medida
                self.set_job(
                    progress=(inicio + 0.45 * (pos + 1)) / len(self.files),
                    status=f"Analizando ({self.medidos}/{len(self.files)}): {rel}{nota}",
                )
        self._comprobar_pausa()
        return medidas

    def _medir_imagen(self, elemento: tuple) -> Optional[dict]:
        """Decide cómo se divide, endereza y recorta una imagen, sin guardar nada. None si no se puede leer."""
        pos, (_idx, rel) = elemento
        if rel in self.absorbidas:
            return {"entradas": [], "en_blanco": False}
        ruta = os.path.join(self.req.in_dir, rel)
        img, firma, encaje = self._leer(rel)
        if img is None:
            return None
        if paginas_tiff(ruta) > 1:
            self.varias_paginas.add(rel)
        ajustes = export_settings(self.req, rel, self.por_archivo)
        unida = rel in self.uniones
        if unida:
            ajustes = ajustes_union(ajustes)
        en_blanco = is_nearly_blank_page(img)
        if en_blanco:
            ajustes = ajustes_pagina_blanca(ajustes)
        motivo_giro, _dudoso = resolver_giro(ajustes, self.req.in_dir, rel, img, en_blanco)
        if motivo_giro and ajustes["rot"] != SIN_GIRAR:
            self.giradas.add(rel)
        rotada = rotate_initial(img, ajustes["rot"])
        _resolve_auto_settings(ajustes, rotada)
        angulos, entradas, claves = {}, [], {}
        for clave, zona in zonas_pagina(rotada, ajustes):
            claves[clave] = clave_zona(ruta, ajustes["rot"], clave, zona, firma)
            if ajustes.get("deskew"):
                angulos[clave] = angulo_automatico(
                    zona, claves[clave], ajustes.get("deskew_method") or "legacy", self.req.deep_analysis)[0]
        for clave, parte, manual in _partes_pagina(img, ajustes, self.req.oriental, angulos, self.req.deep_analysis):
            alto, ancho = parte.shape[:2]
            entrada = {"idx": pos, "file": rel, "caja": manual or (0, 0, ancho, alto), "negro": None,
                       "auto": not manual and bool(ajustes.get("crop"))}
            if entrada["auto"]:
                angulo = angulos.get(clave, 0.0) + angulo_manual(ajustes, clave)
                entrada["caja"], bordes = recorte_automatico(parte, claves[clave], angulo, int(ajustes["pad_px"]),
                                                              encaje if clave == "full" else None)
                if bordes:
                    entrada.update(bordes=bordes, negro=bordes["negro"])
                    if clave == "full":
                        entrada["lomo"] = analizar_lomo(parte, entrada["caja"])
            entradas.append(entrada)
        curva = curva_pagina(self.req.in_dir, rel, None if unida else img, ajustes["contrast"])
        return {"ajustes": ajustes, "angulos": angulos, "curva": curva, "entradas": entradas, "en_blanco": en_blanco,
                "girada": unida or ajustes["rot"] != SIN_GIRAR or bool(ajustes.get("manual_angle"))}

    def _ajustar_recortes(self, plan: list, prefijo: str) -> None:
        """Corrige los recortes automáticos comparando todas las páginas del cómic."""
        con_bordes = [e for e in plan if "bordes" in e]
        igualar_alto_paginas(con_bordes)
        vecinas = [e for e in plan if "lomo" in e]
        if vecinas:
            self.set_job(status=f"{prefijo}comparando las páginas entre sí…")
            igualar_ancho_sueltas(vecinas, quitar_paginas_vecinas(vecinas))
        if self.req.uniform_mode == CON_MARGEN:
            completar_con_papel(con_bordes)
        elif self.req.uniform_mode == MISMA_ALTURA:
            for _archivo, grupo in groupby(plan, key=lambda e: e["file"]):
                mitades = list(grupo)
                cajas = alinear_mitades([e["caja"] for e in mitades], [e["auto"] for e in mitades])
                for e, caja in zip(mitades, cajas, strict=True):
                    e["caja"] = caja
        for e in plan:                                    # libera los perfiles, que ya no hacen falta
            e.pop("lomo", None)
            e.pop("bordes", None)

    def _guardar_imagen(self, rel: str, medida: dict, tamanos: dict, carpeta: str, nombres: List[str]) -> Optional[list]:
        """Escribe las páginas de una imagen con nombre temporal: [(temporal, nombre final)]. None si no se lee."""
        origen = os.path.join(self.req.in_dir, rel)
        img = self._leer(rel)[0]
        if img is None:
            return None
        ajustes = medida["ajustes"]
        partes = _partes_pagina(img, ajustes, self.req.oriental, medida["angulos"], self.req.deep_analysis)
        meta = metadatos_imagen(origen)
        peso = sum(os.path.getsize(os.path.join(self.req.in_dir, r)) for r in filter(None, (rel, self.uniones.get(rel))))
        presupuesto = max(1, peso // len(partes))
        guardadas = []
        for (_clave, parte, _manual), entrada, nombre in zip(partes, medida["entradas"], nombres, strict=True):
            x1, y1, x2, y2 = entrada["caja"]
            pagina = parte[y1:y2, x1:x2]
            if entrada["negro"] is not None:
                pagina = rellenar_esquinas(pagina, entrada["negro"])
            alto = pagina.shape[0]
            if tamanos:
                ajustar = ajustar_a_altura if self.req.uniform_mode == MISMA_ALTURA else ajustar_a_tamano
                pagina = ajustar(pagina, *tamanos[pagina.shape[1] > alto])
            pagina = aplicar_curva(pagina, medida["curva"])
            temporal = os.path.join(carpeta, f"{nombre}.{uuid.uuid4().hex}.tmp.jpg")
            self.temporales.add(temporal)
            if medida["en_blanco"] and medida["curva"] is None and not medida["girada"] and pagina.shape == img.shape \
                    and rel.lower().endswith((".jpg", ".jpeg")):
                shutil.copyfile(origen, temporal)         # no se ha tocado: se copia sin volver a comprimir
            else:
                self._escribir_jpeg(pagina, temporal, presupuesto, meta, pagina.shape[0] / alto)
            guardadas.append((temporal, nombre))
        return guardadas

    def _escribir_jpeg(self, pagina, ruta: str, presupuesto: int, meta: dict, escala: float) -> None:
        if "dpi" in meta:                                 # al cambiar el tamaño cambian los puntos por pulgada
            meta = {**meta, "dpi": tuple(round(v * escala) for v in meta["dpi"])}
        if self.req.match_source_size:
            save_jpeg_target_size(pagina, ruta, presupuesto, self.req.jpeg_quality, **meta)
        else:
            save_jpeg(pagina, ruta, self.req.jpeg_quality, **meta)

    # --- CBZ --------------------------------------------------------------------
    def _paquetes(self) -> list:
        """[(carpeta de las páginas, nombre del CBZ, clave del destino)]"""
        if self.separar:
            return [(carpeta, cbz, self._clave_destino(carpeta)) for _archivos, carpeta, cbz in self.destinos]
        return [(self.req.out_dir, self.req.cbz_name, ".")]

    def _empaquetar(self) -> list:
        """Crea los CBZ que falten y devuelve los nombres de todos."""
        nombres, terminados = [], self.checkpoint["cbz_completed_dest"]
        for carpeta, nombre, destino in self._paquetes():
            paginas = self.checkpoint["exported_by_dest"].get(destino, [])
            if not paginas:
                continue
            if destino not in terminados:
                self._comprobar_pausa()
                self.set_job(status=f"Creando {_nombre_cbz(nombre, carpeta)}…")
                build_cbz(carpeta, paginas, nombre, self.req.out_dir)
                terminados.append(destino)
                self._guardar()
            nombres.append(_nombre_cbz(nombre, carpeta))
        return nombres

    def _borrar_jpg(self) -> None:
        for carpeta, _nombre, destino in self._paquetes():
            for nombre in self.checkpoint["exported_by_dest"].get(destino, []):
                self._comprobar_pausa()
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(carpeta, nombre))
            if self.separar and os.path.isdir(carpeta) and not os.listdir(carpeta):
                os.rmdir(carpeta)


def _marcar_interrumpido(cp_path: str) -> None:
    """Tras un error, deja el último punto confirmado listo para reanudar."""
    with contextlib.suppress(OSError, ValueError):
        with open(cp_path, "r", encoding="utf-8") as f:
            checkpoint = json.load(f)
        checkpoint["status"] = "paused"
        save_checkpoint(cp_path, checkpoint)


def run_export_worker(
    req: Any,
    resume_state: Optional[dict],
    *,
    cancel_event: Any,
    set_job: Callable[..., None],
    validate_selected_files: Callable[[str, Optional[List[str]]], list],
    on_finish: Optional[Callable[[], None]] = None,
) -> None:
    """Ejecuta una exportación, nueva o reanudada, e informa de su estado con `set_job`."""
    req = req.model_copy(update={"in_dir": normalize_path(req.in_dir), "out_dir": normalize_path(req.out_dir)})
    try:
        files = validate_selected_files(req.in_dir, req.selected_files)
        if not files:
            set_job(running=False, progress=1.0, status="No se encontraron imágenes seleccionadas.", done=True, error=None)
            return
        Exportacion(req, files, resume_state, cancel_event, set_job).ejecutar()
    except Exception as e:
        print(traceback.format_exc())
        _marcar_interrumpido(checkpoint_path(req.out_dir))
        set_job(running=False, progress=0.0, status="Error.", done=True, error=f"{type(e).__name__}: {e}")
    finally:
        if on_finish is not None:
            on_finish()
