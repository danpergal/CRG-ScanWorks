import os


def normalize_path(path: str) -> str:
    """Normaliza una ruta expandiendo '~', haciéndola absoluta y resolviendo enlaces simbólicos."""
    return os.path.realpath(os.path.abspath(os.path.expanduser((path or "").strip())))


def path_key(path: str) -> str:
    """Clave canónica comparable según las reglas de mayúsculas/minúsculas del sistema operativo."""
    return os.path.normcase(normalize_path(path))


def is_within_dir(child: str, parent: str, *, allow_same: bool = False) -> bool:
    """Comprueba de forma segura (con realpath + commonpath) que 'child' permanece dentro de 'parent'."""
    child_key = path_key(child)
    parent_key = path_key(parent)
    try:
        common = os.path.commonpath([parent_key, child_key])
    except ValueError:
        return False
    if common != parent_key:
        return False
    return True if allow_same else (child_key != parent_key)
