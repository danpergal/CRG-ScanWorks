#!/usr/bin/env python3
"""Comprueba intérprete, importaciones y rangos de dependencias de CRG ScanWorks."""

import importlib.metadata
import re
import struct
import sys


REQUIREMENTS = {
    "fastapi": ((0, 119, 1), (1, 0, 0)),
    "pydantic": ((2, 12, 1), (3, 0, 0)),
    "uvicorn": ((0, 34, 0), (1, 0, 0)),
    "numpy": ((2, 2, 6), (3, 0, 0)),
    "opencv-python-headless": ((4, 11, 0, 86), (5, 0, 0, 0)),
    "Pillow": ((11, 1, 0), (14, 0, 0)),
}


def version_tuple(value: str) -> tuple[int, ...]:
    match = re.match(r"^(\d+(?:\.\d+){1,3})", value)
    if not match:
        raise ValueError(f"No se reconoce la versión '{value}'.")
    parts = tuple(int(part) for part in match.group(1).split("."))
    return parts + (0,) * (4 - len(parts))


def main() -> int:
    errors = []
    if sys.implementation.name != "cpython":
        errors.append("Se requiere CPython.")
    if sys.version_info < (3, 10):
        errors.append("Se requiere Python 3.10 o posterior.")
    if struct.calcsize("P") * 8 != 64:
        errors.append("Se requiere Python de 64 bits.")

    versions = {}
    for package, (minimum, maximum) in REQUIREMENTS.items():
        try:
            installed = importlib.metadata.version(package)
            parsed = version_tuple(installed)
            if not (parsed >= minimum and parsed < maximum):
                errors.append(
                    f"{package} {installed} fuera del rango admitido "
                    f"({'.'.join(map(str, minimum))} a <{'.'.join(map(str, maximum))})."
                )
            versions[package] = installed
        except importlib.metadata.PackageNotFoundError:
            errors.append(f"Falta la dependencia {package}.")
        except Exception as exc:
            errors.append(f"No se pudo comprobar {package}: {exc}")

    try:
        import fastapi  # noqa: F401
        import uvicorn  # noqa: F401
        import numpy  # noqa: F401
        import cv2  # noqa: F401
        from PIL import Image  # noqa: F401
        import pydantic  # noqa: F401
    except Exception as exc:
        errors.append(f"No se pueden importar las dependencias: {exc}")

    if errors:
        print("\n".join(f"ERROR: {item}" for item in errors), file=sys.stderr)
        return 1

    print(f"Python {sys.version.split()[0]} · 64 bits")
    for package, installed in versions.items():
        print(f"{package}: {installed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
