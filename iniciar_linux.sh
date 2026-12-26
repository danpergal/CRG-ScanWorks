#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

error() {
  printf '\nERROR: %s\n' "$1" >&2
  read -r -p "Pulsa Intro para salir..." || true
  exit 1
}

# Busca primero la versión más reciente disponible y acepta cualquier CPython
# de 64 bits desde 3.10, sin limitarse a una lista cerrada de versiones futuras.
mapfile -t DISCOVERED_PYTHONS < <(compgen -c | grep -E '^python3\.[0-9]+$' | sort -Vu -r || true)
PY_CANDIDATES=(python3.14 python3.13 python3.12 python3.11 python3.10)
# Si no hay una versión conocida instalada, se prueban las versiones futuras detectadas.
for candidate in "${DISCOVERED_PYTHONS[@]}"; do
  [[ " ${PY_CANDIDATES[*]} " == *" ${candidate} "* ]] || PY_CANDIDATES+=("$candidate")
done
PY_CANDIDATES+=(python3)
PYTHON=""
SIN_TK=""
for candidate in "${PY_CANDIDATES[@]}"; do
  command -v "$candidate" >/dev/null 2>&1 || continue
  if "$candidate" -c 'import sys,struct; raise SystemExit(0 if sys.implementation.name == "cpython" and sys.version_info >= (3,10) and struct.calcsize("P")*8 == 64 else 1)' >/dev/null 2>&1; then
    # Se prefiere uno con Tkinter, que hace falta para elegir carpetas.
    if "$candidate" -c 'import tkinter' >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
    [ -n "$SIN_TK" ] || SIN_TK="$candidate"
  fi
done

if [ -z "$PYTHON" ] && [ -n "$SIN_TK" ]; then
  error "Hay un Python compatible ($SIN_TK), pero le falta Tkinter. En Debian/LMDE instala el paquete python3-tk y vuelve a iniciar la aplicación."
fi
[ -n "$PYTHON" ] || error "No se encuentra CPython de 64 bits, versión 3.10 o posterior. Instala una versión compatible y vuelve a ejecutar este archivo."

printf 'Python seleccionado: '
"$PYTHON" --version

VENV_PY="$PWD/.venv/bin/python"
if [ -x "$VENV_PY" ]; then
  BASE_ID=$("$PYTHON" -c 'import sys,struct; print(str(sys.version_info.major)+"."+str(sys.version_info.minor)+"-"+str(struct.calcsize(chr(80))*8))')
  VENV_ID=$("$VENV_PY" -c 'import sys,struct; print(str(sys.version_info.major)+"."+str(sys.version_info.minor)+"-"+str(struct.calcsize(chr(80))*8))' 2>/dev/null || true)
  if [ "$BASE_ID" != "$VENV_ID" ]; then
    printf 'El entorno virtual existente usa Python %s; se recreará para %s.\n' "${VENV_ID:-incompatible}" "$BASE_ID"
    rm -rf .venv
  fi
fi

if [ ! -x "$VENV_PY" ]; then
  printf '\nCreando entorno virtual...\n'
  "$PYTHON" -m venv .venv || error "No se ha podido crear el entorno virtual. En Debian/Ubuntu puede ser necesario instalar el paquete python3-venv correspondiente a la versión elegida."
fi

# Los arranques posteriores no consultan Internet ni ejecutan pip si las
# dependencias ya están instaladas y se pueden importar correctamente.
if ! "$VENV_PY" comprobar_dependencias.py >/dev/null 2>&1; then
  printf '\nInstalando o reparando dependencias compatibles...\n'
  "$VENV_PY" -m pip install --upgrade pip || error "No se ha podido actualizar pip. Comprueba la conexión a Internet."
  INSTALAR=("$VENV_PY" -m pip install --force-reinstall --only-binary=:all: -r requirements.txt)
  if ! "${INSTALAR[@]}" -c versiones.txt; then
    printf '\nLas versiones probadas no están disponibles; se instalan otras compatibles...\n'
    "${INSTALAR[@]}" || error "No se han podido instalar dependencias binarias compatibles con esta versión de Python. Puede que todavía no existan wheels para alguna dependencia."
  fi
  "$VENV_PY" comprobar_dependencias.py || error "Las dependencias se han instalado, pero alguna falta, está fuera del rango admitido o no puede cargarse correctamente."
else
  printf 'Dependencias ya instaladas. Se omite la instalación.\n'
fi

printf '\nIniciando CRG ScanWorks...\n'
exec "$VENV_PY" Manga_Splitter_Web.py
