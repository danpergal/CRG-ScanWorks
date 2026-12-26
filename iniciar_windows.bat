@echo off
REM Sin DelayedExpansion: con ella fallaria una carpeta que tuviera un signo de exclamacion en el nombre.
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title CRG ScanWorks - Python 3.10+

if not exist "Manga_Splitter_Web.py" (
  echo ERROR: Faltan archivos de la aplicacion.
  echo Extrae primero el ZIP completo en una carpeta y ejecuta iniciar_windows.bat desde ella.
  pause
  exit /b 1
)

REM Solo se buscan los Python ya instalados: que "py" no descargue por su cuenta los que falten.
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"

REM Se prueba cada Python instalado, del mas reciente al mas antiguo. Se prefiere uno con Tcl/Tk,
REM que hace falta para elegir carpetas.
set "PY="
set "SIN_TK="
for %%V in (3.14 3.13 3.12 3.11 3.10) do call :probar "py -%%V"
call :probar "py -3"
for %%V in (3.14 3.13 3.12 3.11 3.10) do call :probar "python%%V"
call :probar "python"

if not defined PY if defined SIN_TK (
  echo ERROR: Hay un Python compatible, pero no incluye Tcl/Tk, necesario para seleccionar carpetas.
  echo Modifica o repara Python e incluye la opcion Tcl/Tk and IDLE.
  pause
  exit /b 1
)
if not defined PY (
  echo ERROR: No se encuentra Python de 64 bits version 3.10 o posterior.
  echo Instala una version CPython de 64 bits desde https://www.python.org/downloads/windows/
  echo No es necesario desinstalar otras versiones de Python.
  pause
  exit /b 1
)

echo Python seleccionado:
%PY% --version

REM Si existe un entorno virtual creado con otra version de Python, se recrea.
REM La ruta es relativa porque asi no importa que caracteres tenga la carpeta.
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" goto crear_venv
set "BASE_VER=0"
for /f %%V in ('%PY% -c "import sys; print(sys.version_info[0]*100+sys.version_info[1])"') do set "BASE_VER=%%V"
"%VPY%" -c "import sys; raise SystemExit(sys.version_info[0]*100+sys.version_info[1] != %BASE_VER% or sys.maxsize == 2**31-1)" >nul 2>nul
if %errorlevel% equ 0 goto venv_listo
echo El entorno virtual existente es de otra version de Python o esta danado; se recreara.
rmdir /s /q ".venv"
if exist ".venv" goto error_venv

:crear_venv
echo Creando entorno virtual...
%PY% -m venv .venv
if %errorlevel% neq 0 goto error_venv
if not exist "%VPY%" goto error_venv

:venv_listo
REM Primero se comprueba si el entorno ya tiene todo lo necesario.
REM Si las importaciones funcionan, no se ejecuta pip ni se consulta Internet.
echo.
echo Comprobando las dependencias instaladas...
"%VPY%" comprobar_dependencias.py >nul 2>nul
if %errorlevel% neq 0 goto instalar_deps

echo Dependencias ya instaladas. Se omite la instalacion.
goto iniciar_app

:instalar_deps
echo.
echo Instalando o reparando dependencias compatibles con Python...
"%VPY%" -m pip install --upgrade pip
if %errorlevel% neq 0 goto error_pip
"%VPY%" -m pip install --force-reinstall --only-binary=:all: -r requirements.txt -c versiones.txt
if %errorlevel% equ 0 goto verificar_deps
echo Las versiones probadas no estan disponibles; se instalan otras compatibles...
"%VPY%" -m pip install --force-reinstall --only-binary=:all: -r requirements.txt
if %errorlevel% neq 0 goto error_deps

:verificar_deps

echo.
echo Verificando las dependencias instaladas...
"%VPY%" comprobar_dependencias.py
if %errorlevel% neq 0 goto error_import

echo Dependencias instaladas correctamente.

:iniciar_app
echo.
echo Iniciando CRG ScanWorks...
"%VPY%" Manga_Splitter_Web.py
if %errorlevel% neq 0 goto error_start
goto fin

:error_venv
echo ERROR: No se ha podido crear o preparar el entorno virtual.
goto fallo
:error_pip
echo ERROR: No se ha podido actualizar pip. Comprueba la conexion a Internet.
goto fallo
:error_deps
echo ERROR: No se han podido instalar dependencias binarias compatibles.
echo Puede que esta version o arquitectura de Python aun no tenga wheels disponibles.
echo Conserva este mensaje para diagnosticarlo.
goto fallo
:error_import
echo ERROR: Falta alguna dependencia, hay una version fuera del rango admitido o no puede cargarse.
goto fallo
:error_start
echo ERROR: La aplicacion se ha cerrado con un error.
goto fallo
:fallo
echo.
echo No se ha iniciado la aplicacion. Conserva este mensaje para diagnosticar el problema.
pause
exit /b 1
:fin
endlocal
exit /b 0

REM Uso: call :probar "orden de Python". Rellena PY o SIN_TK si sirve.
:probar
if defined PY exit /b 0
%~1 -c "import sys,struct; raise SystemExit(0 if sys.implementation.name == 'cpython' and sys.version_info >= (3,10) and struct.calcsize(chr(80))*8 == 64 else 1)" >nul 2>nul
if %errorlevel% neq 0 exit /b 0
%~1 -c "import tkinter" >nul 2>nul
if %errorlevel% neq 0 (
  set "SIN_TK=%~1"
) else (
  set "PY=%~1"
)
exit /b 0
