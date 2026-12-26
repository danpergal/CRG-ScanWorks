import io
import os
import re
import time
import uuid
import zipfile
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 250_000_000

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")
MAX_PIXELES = 250_000_000   # ~16 000 x 16 000: más que cualquier escaneo real; evita «bombas» de descompresión


# Pillow reconoce muchos formatos por su contenido, no por la extensión. Solo se le dejan abrir los que se admiten.
Image.init()      # sin esto, al limitar los formatos, Pillow no carga los de TIFF y WebP
FORMATOS_PILLOW = ("JPEG", "PNG", "TIFF", "WEBP")


def abrir_cabecera(path: str) -> Image.Image:
    """Abre una imagen leyendo solo su cabecera."""
    return Image.open(path, formats=FORMATOS_PILLOW)


def _imread_unicode(path: str):
    # Se comprueba el tamaño y la orientación EXIF leyendo solo la cabecera antes de descomprimir.
    try:
        with abrir_cabecera(path) as cab:
            ancho, alto = cab.size
            if ancho * alto > MAX_PIXELES:
                return None
            try:
                raw_orient = cab.getexif().get(274, 1)
                orientation = int(raw_orient) if raw_orient is not None else 1
            except (TypeError, ValueError):
                orientation = 1
            if 2 <= orientation <= 8:
                # ImageOps.exif_transpose aplica EXIF 2..8 de forma uniforme en JPEG, WebP, PNG y TIFF
                # y evita inconsistencias entre decodificadores de OpenCV según formato o versión de libtiff.
                transposed = ImageOps.exif_transpose(cab).convert("RGB")
                return cv2.cvtColor(np.asarray(transposed), cv2.COLOR_RGB2BGR)
    except Image.DecompressionBombError:
        return None
    except Exception:
        pass  # formato que Pillow no reconoce o falla al decodificar: que lo intente OpenCV
    try:
        data = np.fromfile(path, dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _output_names_for_sources(plan: list, source_files: list, used_names: Optional[set] = None) -> dict:
    """Nombres basados en el archivo fuente; resuelve colisiones incluso entre grupos."""
    counts = {}
    for entry in plan:
        counts[entry["file"]] = counts.get(entry["file"], 0) + 1
    used = used_names if used_names is not None else set()
    result = {}
    for rel in source_files:
        if rel not in counts:
            continue
        stem = os.path.splitext(os.path.basename(rel))[0]
        n = counts[rel]
        names = [f"{stem}.jpg"] if n == 1 else [f"{stem}_{i + 1}.jpg" for i in range(n)]
        # Si hay nombres base repetidos en subcarpetas, incorpora la ruta padre.
        if any(name.casefold() in used for name in names):
            parent = os.path.dirname(rel).replace("\\", "_").replace("/", "_")
            prefix = f"{parent}_" if parent else ""
            names = [f"{prefix}{stem}.jpg"] if n == 1 else [f"{prefix}{stem}_{i + 1}.jpg" for i in range(n)]
        # También cubre colisiones entre un original llamado foo_1 y la segunda
        # mitad de foo, sin sobrescribir nunca una página anterior.
        if any(name.casefold() in used for name in names):
            base = os.path.splitext(names[0])[0]
            k = 2
            while True:
                candidate = f"{base}__{k}"
                trial = [candidate + ".jpg"] if n == 1 else [f"{candidate}_{i + 1}.jpg" for i in range(n)]
                if not any(name.casefold() in used for name in trial):
                    names = trial
                    break
                k += 1
        used.update(name.casefold() for name in names)
        result[rel] = names
    return result


def metadatos_imagen(path: str) -> dict:
    """Perfil de color y puntos por pulgada del original, listos para guardarlos en el JPEG."""
    try:
        with abrir_cabecera(path) as cab:
            perfil, ppp = cab.info.get("icc_profile"), cab.info.get("dpi")
    except Exception:
        return {}
    meta = {}
    # Un perfil CMYK o de grises no sirve para el JPEG RGB que se guarda.
    if perfil and perfil[16:20] == b"RGB ":
        meta["icc_profile"] = perfil
    try:
        if ppp and round(float(ppp[0])) == round(float(ppp[1])) and float(ppp[0]) >= 30:
            meta["dpi"] = (float(ppp[0]), float(ppp[1]))
    except (TypeError, ValueError, OverflowError, ZeroDivisionError):
        pass
    return meta


def paginas_tiff(path: str) -> int:
    """Páginas de un TIFF, sin contar miniaturas. 1 para cualquier otro formato."""
    if not path.lower().endswith((".tif", ".tiff")):
        return 1
    try:
        with abrir_cabecera(path) as cab:
            n = 0
            for i in range(getattr(cab, "n_frames", 1)):
                cab.seek(i)
                n += not int(cab.tag_v2.get(254, 0)) & 1
            return max(1, n)
    except Exception:
        return 1


def save_jpeg(img: np.ndarray, out_path: str, quality: int = 93, **meta) -> None:
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    Image.fromarray(rgb).save(out_path, format="JPEG", quality=int(quality), optimize=True, **meta)


# Calidad mínima al aproximar el peso al del original (la interfaz la muestra).
CALIDAD_MINIMA_PESO = 80


def save_jpeg_target_size(img: np.ndarray, out_path: str, target_bytes: int,
                          preferred_quality: int = 93, **meta) -> tuple[int, int]:
    """Codifica un JPEG intentando aproximarse a un presupuesto de bytes.

    Solo reduce la calidad respecto a la configurada cuando hace falta para
    acercarse al objetivo. Si el presupuesto permitiría un archivo mayor, no
    infla artificialmente el JPEG ni aumenta la calidad elegida por el usuario.
    Nunca baja de CALIDAD_MINIMA_PESO, salvo que se haya elegido una calidad menor.
    Devuelve (bytes_escritos, calidad_elegida).
    """
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb)
    target = max(1, int(target_bytes))
    q_pref = max(1, min(100, int(preferred_quality)))
    q_min = min(CALIDAD_MINIMA_PESO, q_pref)
    sizes: dict[int, int] = {}
    best_q: Optional[int] = None
    best_data: Optional[bytes] = None

    def encode(q: int) -> int:
        nonlocal best_q, best_data
        if q not in sizes:
            buffer = io.BytesIO()
            pil.save(buffer, format="JPEG", quality=q, optimize=True, **meta)
            raw = buffer.getvalue()
            sz = len(raw)
            sizes[q] = sz
            if best_q is None or (abs(sz - target), -q) < (abs(sizes[best_q] - target), -best_q):
                best_q = q
                best_data = raw
        return sizes[q]

    preferred_size = encode(q_pref)
    if preferred_size > target:
        # La relación calidad/tamaño es casi monótona. Buscamos dentro del
        # intervalo permitido y conservamos en memoria solo el mejor resultado.
        lo, hi = q_min, q_pref
        while lo <= hi:
            mid = (lo + hi) // 2
            size = encode(mid)
            if size < target:
                lo = mid + 1
            elif size > target:
                hi = mid - 1
            else:
                break
        for q in (q_min, q_pref, max(q_min, min(q_pref, lo)),
                  max(q_min, min(q_pref, hi)), max(q_min, min(q_pref, lo - 1)),
                  max(q_min, min(q_pref, hi + 1))):
            encode(q)
    assert best_q is not None and best_data is not None
    with open(out_path, "wb") as f:
        f.write(best_data)
    return len(best_data), best_q


def _page_sort_key(fname: str):
    """Orden natural de la ruta: «pag2» antes que «pag10», «Serie-0002» antes que «Serie-0010»."""
    # En el resultado de split, las posiciones impares son los números. No sirve isdigit(): acepta «²».
    partes = re.split(r"(\d+)", fname.replace("\\", "/"))
    return [(0, int(t), "") if i % 2 else (1, 0, t.casefold()) for i, t in enumerate(partes)]


def reemplazar(origen: str, destino: str) -> None:
    """os.replace con paciencia: en Windows, el antivirus o la copia en la nube pueden tener abierto el archivo un
    momento justo después de escribirlo."""
    for espera in (0.05, 0.1, 0.2, 0.4, 0.8, 1.5):
        try:
            os.replace(origen, destino)
            return
        except PermissionError:
            time.sleep(espera)
    os.replace(origen, destino)


def list_image_files(root_dir: str) -> list[str]:
    result = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        # Las carpetas de resultados no son originales, estén al nivel que estén.
        dirnames[:] = [d for d in dirnames if d.casefold() != "procesadas"]
        for f in filenames:
            if f.lower().endswith(IMAGE_EXTS):
                result.append(os.path.relpath(os.path.join(dirpath, f), root_dir))
    return sorted(result, key=_page_sort_key)


def _nombre_cbz(cbz_name: str, out_dir: str) -> str:
    nombre = os.path.basename(cbz_name.strip() or os.path.basename(os.path.abspath(out_dir)) or "tomo")
    return nombre if nombre.lower().endswith(".cbz") else nombre + ".cbz"


def build_cbz(out_dir, jpg_files, cbz_name, cbz_dir=None) -> str:
    """Empaqueta las páginas de `out_dir` en `cbz_dir` (por defecto, la misma carpeta). Se escribe aparte y se
    renombra al final: un corte a mitad no daña el CBZ anterior."""
    cbz_path = os.path.join(cbz_dir or out_dir, _nombre_cbz(cbz_name, out_dir))
    temporal = f"{cbz_path}.{uuid.uuid4().hex}.tmp"
    try:
        with zipfile.ZipFile(temporal, "w", compression=zipfile.ZIP_STORED) as zf:
            for fname, arcname in nombres_en_cbz(jpg_files):
                full_path = os.path.join(out_dir, fname)
                if os.path.isfile(full_path):
                    zf.write(full_path, arcname=arcname)
        reemplazar(temporal, cbz_path)
    finally:
        if os.path.exists(temporal):
            os.remove(temporal)
    return cbz_path


_NUM_PAGINA = re.compile(r"(?:[\s._-]+(?:p|pg|pag|page))?[\s._-]*[(\[]?\d+[a-z]?[)\]]?$", re.I)


_FINAL = re.compile(
    r"(?:^|[\s._-])(?:contra[\s._-]?(?:portada|cubierta)|back(?:[\s._-]?cover)?|cr[eé]ditos|credits)$", re.I)
_PORTADA = re.compile(r"(?:^|[\s._-])(?:portada|cubierta|(?:front[\s._-]?)?cover)$", re.I)


def _posicion_especial(tallo: str) -> int:
    """-1 = portada, 1 = contraportada o créditos, 0 = página normal."""
    base = _NUM_PAGINA.sub("", tallo).strip(" ._-")
    if _FINAL.search(base):
        return 1
    return -1 if _PORTADA.search(base) else 0


def _serie_y_numero(rel_path: str) -> tuple[str, bool]:
    """(nombre sin el número de página final, si tenía número)."""
    tallo = os.path.splitext(os.path.basename(rel_path))[0]
    return _NUM_PAGINA.sub("", tallo).strip(" ._-"), _NUM_PAGINA.search(tallo) is not None


def _limpiar_nombre(nombre: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nombre).strip(" .") or "tomo"


def _nombre_grupo(carpeta: str, serie: str) -> str:
    padre = os.path.basename(carpeta)
    return _limpiar_nombre(" - ".join(p for p in (padre, serie) if p))


def _series_de_carpeta(rutas: list) -> dict:
    """{ruta: serie} para los archivos de UNA carpeta. Las páginas sueltas (portada, créditos, mapas…)
    se unen a la serie numerada de la carpeta si solo hay una, o a aquella cuyo nombre comparten."""
    datos = {r: _serie_y_numero(r) for r in rutas}
    # Páginas ya divididas por esta aplicación («Tomo 012_1», «Tomo 012_2»): la serie es «Tomo», no «Tomo 012».
    tallos = {}
    for r in rutas:
        tallos.setdefault(datos[r][0], set()).add(os.path.splitext(os.path.basename(r))[0])
    divididas = {serie for serie, nombres in tallos.items()
                 if re.search(r"\d{2,}$", serie) and nombres <= {f"{serie}_1", f"{serie}_2"}}
    if len(divididas) > 1:
        datos.update({r: _serie_y_numero(datos[r][0] + ".jpg") for r in rutas if datos[r][0] in divididas})
    numeradas = [r for r in rutas if datos[r][1]]
    paginas = [r for r in numeradas
               if not _posicion_especial(os.path.splitext(os.path.basename(r))[0])] or numeradas
    series = {}
    for r in paginas:
        series.setdefault(datos[r][0].casefold(), datos[r][0])
    resultado = {}
    for r in rutas:
        serie = datos[r][0]
        if r in paginas:
            resultado[r] = series[serie.casefold()]
        elif len(series) <= 1:
            resultado[r] = next(iter(series.values()), "")
        else:
            afines = [v for k, v in series.items()
                      if k and re.match(re.escape(k) + r"(?![^\W_])", serie.casefold())]
            resultado[r] = max(afines, key=len) if afines else serie
    return resultado


def agrupar_por_comic(files: list) -> list:
    """[(nombre, [(idx, rel_path), …]), …]. Cada carpeta (por su ruta completa) forma grupos propios, con la
    portada al principio y la contraportada y los créditos al final. Los nombres nunca se repiten."""
    por_carpeta = {}
    for rel_path in files:
        por_carpeta.setdefault(os.path.dirname(rel_path), []).append(rel_path)
    series = {}
    for rutas in por_carpeta.values():
        series.update(_series_de_carpeta(rutas))
    grupos = {}
    for idx, rel_path in enumerate(files):
        grupos.setdefault((os.path.dirname(rel_path), series[rel_path]), []).append((idx, rel_path))

    nombres = {clave: _nombre_grupo(*clave) for clave in grupos}
    repetidos = [n.casefold() for n in nombres.values()]
    usados, resultado = set(), []
    for clave, lista in grupos.items():
        nombre = nombres[clave]
        if repetidos.count(nombre.casefold()) > 1:
            # Mismo nombre en carpetas distintas: se añade la ruta («Tomo1 - Cap1», «Tomo2 - Cap1»).
            ruta = clave[0].replace("\\", "/").split("/")
            nombre = _limpiar_nombre(" - ".join(p for p in (*ruta, clave[1]) if p))
        base, k = nombre, 2
        while nombre.casefold() in usados:
            nombre, k = f"{base} ({k})", k + 1
        usados.add(nombre.casefold())
        lista.sort(key=lambda par: _posicion_especial(os.path.splitext(os.path.basename(par[1]))[0]))
        resultado.append((nombre, lista))
    return resultado


def paginas_del_tomo(in_dir: str, rel_path: str) -> list:
    """Archivos del mismo cómic que `rel_path`, él incluido y en orden."""
    for _nombre, lista in agrupar_por_comic(list_image_files(in_dir)):
        rutas = [rel for _idx, rel in lista]
        if rel_path in rutas:
            return rutas
    return [rel_path]


def nombres_en_cbz(jpg_files: list) -> list:
    """[(archivo, nombre dentro del CBZ)]. Los lectores ordenan por nombre: solo si hace falta, se antepone
    un prefijo para que la portada quede la primera y los créditos los últimos."""
    natural = sorted(jpg_files, key=_page_sort_key)
    posicion = {f: _posicion_especial(os.path.splitext(f)[0]) for f in natural}
    deseado = sorted(natural, key=posicion.get)
    if deseado == natural:
        return [(f, f) for f in natural]
    prefijo = {-1: "000_", 0: "", 1: "zzz_"}
    return [(f, prefijo[posicion[f]] + f) for f in deseado]
